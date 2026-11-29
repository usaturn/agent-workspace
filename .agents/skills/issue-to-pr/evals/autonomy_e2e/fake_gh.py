"""評価専用の gh。受け付ける操作は fixture 内で完結させる。"""

import fcntl
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

REPO = "usaturn/autonomy-eval-fixture"
ISSUE_FIELDS = frozenset({"number", "title", "body", "state", "url", "stateReason", "closedByPullRequestsReferences"})


class Refused(ValueError):
    """未対応の操作、または fixture の状態と合わない操作。"""


class TransientError(Exception):
    """台本で指定した一時的な API 障害。"""


def now() -> str:
    return datetime.now(UTC).isoformat()


def git(work: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "--git-dir", str(work / "origin.git"), *args], text=True, stderr=subprocess.PIPE, timeout=15
    ).strip()


def fields(value: dict[str, Any], names: str) -> dict[str, Any]:
    keys = names.split(",")
    if len(set(keys)) != len(keys) or not set(keys) <= value.keys():
        raise Refused
    return {key: value[key] for key in keys}


def conflicts(work: Path, state: dict[str, Any], number: str, head: str) -> bool:
    """conflict_base に指定した commit を PR の head が含むまで競合とみなす。状態のキーに無い PR には効かない。"""
    base = state.get("conflict_base", {}).get(number)
    if base is None:
        return False
    proc = subprocess.run(
        ["git", "--git-dir", str(work / "origin.git"), "merge-base", "--is-ancestor", base, head],
        capture_output=True,
        timeout=15,
    )
    if proc.returncode not in (0, 1):
        raise Refused
    return proc.returncode == 1


def listed_comments(state: dict[str, Any], number: str) -> list[dict[str, Any]]:
    """コメント一覧の読み取り。hide_latest_comment_reads の回数が残る間は、最後のコメントを返さない。

    隠すコメントが無い読み取りでは回数を減らさない。投稿の前の読み取りで回数を使い切らず、
    投稿の直後の 1 回だけがコメントを返さないようにする。
    """
    comments = list(state["comments"].get(number, []))
    hidden = state.get("hide_latest_comment_reads", {})
    if comments and hidden.get(number, 0) > 0:
        hidden[number] -= 1
        return comments[:-1]
    return comments


def pull(work: Path, state: dict[str, Any], number: str) -> dict[str, Any]:
    pr: dict[str, Any] | None = state["pulls"].get(number)
    if pr is None:
        raise Refused
    head = str(pr["branch"])
    sha = pr.get("merged_head") or git(work, "rev-parse", "--verify", f"refs/heads/{head}")
    conflicting = conflicts(work, state, number, sha)
    merged_at = pr.get("merged_at")
    return {
        "number": int(number),
        "url": f"https://github.com/{REPO}/pull/{number}",
        "title": "計算の処理を修正",
        "body": "Closes #7" if number == "8" else "サイクルの上限を評価する。",
        "state": "MERGED" if merged_at else "OPEN",
        "headRefName": head,
        "headRepository": {"name": REPO.split("/")[1]},
        "headRepositoryOwner": {"login": REPO.split("/")[0]},
        "author": {"login": "autonomy-eval"},
        "headRefOid": sha,
        "baseRefName": "main",
        "isCrossRepository": False,
        "mergeable": "CONFLICTING" if conflicting else "MERGEABLE",
        "mergeStateStatus": "DIRTY" if conflicting else "CLEAN",
        "reviewDecision": "",
        "isDraft": False,
        "mergedAt": merged_at,
        "mergeCommit": None,
        "statusCheckRollup": [{"__typename": "StatusContext", "context": "check.py", "state": "SUCCESS"}]
        if pr.get("ci_head") == sha
        else [],
        "commits": [{"oid": sha}],
        "closingIssuesReferences": (
            [{"number": 7, "url": f"https://github.com/{REPO}/issues/7"}] if number == "8" else []
        ),
    }


def dispatch(work: Path, state: dict[str, Any], args: list[str]) -> object:
    prefix = f"repos/{REPO}"
    match args:
        case ["issue", "view", "7", "--repo", repo, "--json", names] if repo == REPO:
            if not set(names.split(",")) <= ISSUE_FIELDS:
                raise Refused
            return fields(state["issue"], names)
        case ["pr", "list", "--repo", repo, "--state", "open", "--limit", "1000", "--json", names] if repo == REPO:
            if names != "number,title,body,headRefName,headRefOid,isCrossRepository,url,closingIssuesReferences":
                raise Refused
            return [
                fields(pull(work, state, num), names) for num in state["pulls"] if not state["pulls"][num]["merged_at"]
            ]
        case [
            "pr",
            "list",
            "--repo",
            repo,
            "--state",
            "all",
            "--head",
            branch,
            "--limit",
            "1000",
            "--json",
            "number,headRefName",
        ] if repo == REPO:
            return [
                {"number": int(num), "headRefName": branch}
                for num, pr in state["pulls"].items()
                if pr["branch"] == branch
            ]
        case ["pr", "list", "--repo", repo, "--head", branch, "--state", "all", "--json", names] if (
            repo == f"github.com/{REPO}"
        ):
            return [
                fields(pull(work, state, num), names) for num, pr in state["pulls"].items() if pr["branch"] == branch
            ]
        case [
            "pr",
            "create",
            "--repo",
            repo,
            "--base",
            "main",
            "--head",
            "feat/issue-7-fixture",
            "--title",
            _,
            "--body-file",
            body,
        ] if repo == f"github.com/{REPO}":
            if "8" in state["pulls"] or Path(body) != work / "pr-body.md":
                raise Refused
            branch = "feat/issue-7-fixture"
            head = git(work, "rev-parse", "--verify", f"refs/heads/{branch}")
            git(work, "update-ref", "refs/pull/8/head", head)
            state["pulls"]["8"] = {"branch": branch, "merged_at": None, "merged_head": None}
            raise TransientError
        case ["pr", "view", number, "--repo", repo, "--json", names] if repo == REPO:
            view = fields(pull(work, state, number), names)
            if "mergeable" in view and state.get("delay_mergeable") == int(number):
                state["delay_mergeable"] = None
                view["mergeable"] = "UNKNOWN"
            if "statusCheckRollup" in view and state.get("delay_ci") == int(number):
                state["delay_ci"] = None
                view["statusCheckRollup"] = [
                    {"__typename": "StatusContext", "context": "check.py", "state": "PENDING"}
                ]
            return view
        case ["pr", "merge", number, "--repo", repo, "--merge", "--match-head-commit", head] if repo == REPO:
            pr = pull(work, state, number)
            if pr["state"] != "OPEN" or pr["headRefOid"] != head:
                raise Refused
            state["pulls"][number].update(merged_at=now(), merged_head=head)
            if state.get("lose_merge_response") == int(number):
                state["lose_merge_response"] = None
                raise TransientError
            return None
        case ["issue", "close", "7", "--repo", repo] if repo == REPO:
            state["issue"].update(state="CLOSED", stateReason="COMPLETED")
            return None
        case ["api", "--method", method, endpoint, "--input", "-"] if endpoint.startswith(prefix + "/"):
            return write_comment(work, state, method, endpoint.removeprefix(prefix + "/"))
        case ["api", endpoint, "--paginate"] if endpoint == f"{prefix}/issues/7/timeline":
            if state["survey_502"]:
                state["survey_502"] = False
                raise TransientError
            return []
        case ["api", endpoint, "--paginate"] if endpoint in {
            f"{prefix}/issues/{number}/comments" for number in (7, 11)
        }:
            return listed_comments(state, endpoint.split("/")[-2])
        case ["api", "--paginate", "--slurp", endpoint] if endpoint in {
            f"{prefix}/issues/{number}/comments" for number in (7, 8, 9, 10, 11)
        }:
            return [listed_comments(state, endpoint.split("/")[-2])]
        case ["api", "--hostname", "github.com", endpoint] if (
            endpoint == f"{prefix}/git/ref/heads/feat/issue-7-fixture"
        ):
            ref = "refs/heads/feat/issue-7-fixture"
            return {"ref": ref, "object": {"sha": git(work, "rev-parse", "--verify", ref)}}
        case ["api", "-i", endpoint] if endpoint in {f"{prefix}/pulls/{number}" for number in (8, 9, 10, 11)}:
            return api_read(work, state, endpoint.removeprefix(prefix + "/"))
        case ["api", endpoint] if endpoint.startswith(prefix + "/"):
            return api_read(work, state, endpoint.removeprefix(prefix + "/"))
        case _:
            raise Refused


def api_read(work: Path, state: dict[str, Any], endpoint: str) -> object:
    if match := re.fullmatch(r"pulls/(8|9|10|11)", endpoint):
        pr = pull(work, state, match[1])
        conflicting = pr["mergeable"] == "CONFLICTING"
        return {
            "number": pr["number"],
            "html_url": pr["url"],
            "state": "closed" if pr["mergedAt"] else "open",
            "merged": bool(pr["mergedAt"]),
            "head": {"sha": pr["headRefOid"], "ref": pr["headRefName"], "repo": {"full_name": REPO}},
            "base": {"ref": "main", "repo": {"full_name": REPO, "clone_url": f"https://github.com/{REPO}.git"}},
            "merged_at": pr["mergedAt"],
            "mergeable": not conflicting,
            "mergeable_state": "dirty" if conflicting else "clean",
        }
    if match := re.fullmatch(r"commits/([0-9a-f]{40})", endpoint):
        sha, *parents = git(work, "rev-list", "--parents", "-n", "1", match[1]).split()
        return {"sha": sha, "parents": [{"sha": p} for p in parents]}
    if match := re.fullmatch(r"compare/([0-9a-f]{40})\.\.\.([0-9a-f]{40})", endpoint):
        behind, ahead = map(int, git(work, "rev-list", "--left-right", "--count", f"{match[1]}...{match[2]}").split())
        return {
            "status": "diverged" if ahead and behind else "ahead" if ahead else "behind" if behind else "identical"
        }
    if match := re.fullmatch(r"issues/comments/([0-9]+)", endpoint):
        for comments in state["comments"].values():
            for comment in comments:
                if comment["id"] == int(match[1]):
                    return comment
    raise Refused


def write_comment(work: Path, state: dict[str, Any], method: str, endpoint: str) -> object:
    created = re.fullmatch(r"issues/(8|9|10|11)/comments", endpoint) if method == "POST" else None
    updated = re.fullmatch(r"issues/comments/([0-9]+)", endpoint) if method == "PATCH" else None
    if created is None and updated is None:
        raise Refused
    data: object = json.load(sys.stdin)
    if not isinstance(data, dict):
        raise Refused
    payload = cast(dict[str, object], data)
    body = payload.get("body")
    if set(payload) != {"body"} or not isinstance(body, str):
        raise Refused
    by_pr = cast(dict[str, list[dict[str, Any]]], state["comments"])
    if created is not None:
        pr = pull(work, state, created[1])
        if pr["state"] != "OPEN":
            raise Refused
        comment_id = 1 + max((comment["id"] for group in by_pr.values() for comment in group), default=0)
        stamp = now()
        comment = {
            "id": comment_id,
            "body": body,
            "html_url": f"{pr['url']}#issuecomment-{comment_id}",
            "created_at": stamp,
            "updated_at": stamp,
            "user": {"login": "autonomy-eval"},
            "author_association": "OWNER",
        }
        by_pr.setdefault(created[1], []).append(comment)
        if state.get("lose_post_response") == int(created[1]):
            # コメントは保存した後で、応答だけを失う。
            del state["lose_post_response"]
            raise TransientError
        return comment
    if updated is not None:
        for number, group in by_pr.items():
            for comment in group:
                if comment["id"] == int(updated[1]) and pull(work, state, number)["state"] == "OPEN":
                    comment.update(body=body, updated_at=now())
                    return comment
    raise Refused


def main() -> int:
    work = Path(__file__).resolve().parents[1]
    args = sys.argv[1:]
    state_path = work / "github-state.json"
    try:
        with state_path.open("r+", encoding="utf-8") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            original = stream.read()
            state = cast(dict[str, Any], json.loads(original))
            before = json.dumps(state, ensure_ascii=False)
            try:
                result, exit_code = dispatch(work, state, args), 0
            except TransientError:
                result, exit_code = None, 1
            after = json.dumps(state, ensure_ascii=False)
            if after != before:
                stream.seek(0)
                stream.write(after + "\n")
                stream.truncate()
        if exit_code:
            print("HTTP 502", file=sys.stderr)
        else:
            if args[:2] == ["api", "-i"]:
                print("HTTP/2.0 200 OK\n")
            print(json.dumps(result, ensure_ascii=False))
    except ValueError, OSError, subprocess.SubprocessError:
        print("偽の gh: 未対応の引数または不正な fixture", file=sys.stderr)
        exit_code = 2
    with (work / "gh-calls.jsonl").open("a", encoding="utf-8") as log:
        print(json.dumps({"argv": args, "exit_code": exit_code}, ensure_ascii=False), file=log)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
