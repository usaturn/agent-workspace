"""PR 修正ループの helper を、一時 Git・ローカルの bare remote・偽の gh で動かすための fixture。

テストの途中で計画担当（review-fix-planning）の代わりに、記録の投稿・commit の push・マージを模す。
実際のエージェントと GitHub は使わない。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

SKILL_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[4]
REPOSITORY = "usaturn/maatlog-poc"
NUMBER = 900
BRANCH = "feature/demo"
PR_URL = f"https://github.com/{REPOSITORY}/pull/{NUMBER}"
PLANNER_MODEL = "claude-opus-5-5"


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


LOOP: Any = _load("pr_review_fix_loop_helper", SKILL_DIR / "scripts/loop.py")
RECORDS: Any = _load("pr_review_fix_loop_records", REPO_ROOT / ".agents/scripts/review_records.py")
FINDINGS: Any = _load("pr_review_fix_loop_findings", REPO_ROOT / ".agents/scripts/review_findings.py")


def candidates_document(
    head: str,
    base: str,
    model: str,
    review_file: str,
    *,
    findings: int = 0,
    agent_id: str = "alpha",
    role: str = "inspect",
) -> dict[str, Any]:
    """review_findings.validate_document を通る v2 の候補一覧（pr-review の complete が保存する形）。"""
    items = [
        {
            "id": f"H-{index}",
            "severity": "High",
            "title": f"テストの指摘 {index}",
            "locations": [f"change.txt:{index}"],
            "detected_head": head[:12],
            "confidence": "verified",
            "pr_relation": {"value": "introduced", "basis": "この PR が足した行"},
            "property": "テストの性質",
            "variants": [],
            "statement_sites": [],
        }
        for index in range(1, findings + 1)
    ]
    return {
        "schema": "review-findings/v2",
        "kind": "candidates",
        "source": "reviewer",
        "pr": {"repository": REPOSITORY, "number": NUMBER},
        "reviewed_head": head,
        "base": base,
        "reviewer": {
            "model": model,
            "runtime": "pi",
            "review_file": review_file,
            "provenance": {
                "agent_id": agent_id,
                "role": role,
                "provider": "unknown",
                "effort": "unknown",
                "session_id": "unknown",
                "cli_version": "unknown",
                "run_id": "unknown",
                "request_id": "unknown",
                "skills": [{"path": ".agents/skills/pr-review/SKILL.md", "sha256": "0" * 64}],
            },
        },
        "skill": {"path": ".agents/skills/pr-review/SKILL.md", "sha256": "0" * 64},
        "timing": {
            "started_at": "2026-10-08T15:00:00Z",
            "finished_at": "2026-10-08T15:01:00Z",
            "seconds": 60,
            "waiting_seconds": None,
        },
        "coverage": {"read": ["PR 全体の差分"], "checks": [], "declined": []},
        "findings": items,
        "unverified_candidates": [],
    }


def review_markdown(head: str, model: str, *, findings: int = 0, runtime: str = "pi") -> str:
    """candidates_document と check_pair で一致する本文。"""
    sections = "".join(
        f"## High\n\n### H-{index}: テストの指摘 {index}【検証済み】\n\n"
        f"- 位置: `change.txt:{index}`\n- 検出時 HEAD: `{head[:12]}`\n- 内容: テスト\n\n"
        for index in range(1, findings + 1)
    )
    return (
        f"- 対象: PR #{NUMBER} / head {head[:12]} / 2026-10-08\n"
        f"- レビュアー: {model}（ランタイム: {runtime}）\n\n"
        "## Review history\n\n| Reviewed at (UTC) | HEAD | Mode |\n|---|---|---|\n"
        f"| 2026-10-08T15:00:00Z | `{head[:12]}` | Initial |\n\n"
        f"## Summary\n\nテスト\n\n{sections}"
    )


def write_pair(
    review_dir: Path,
    model: str,
    head: str,
    base: str,
    *,
    commit: bool = False,
    findings: int = 0,
    runtime: str = "pi",
    agent_id: str = "alpha",
    role: str = "inspect",
) -> tuple[Path, Path]:
    """レビューディレクトリに成果 2 件を置く。commit=True は指定 commit のレビューの保存名。"""
    stem = f"{model}-commit-{head}" if commit else model
    review = review_dir / f"{stem}.md"
    candidates = review_dir / "findings" / f"{stem}-{head[:12]}.json"
    candidates.parent.mkdir(parents=True, exist_ok=True)
    document = candidates_document(head, base, model, review.name, findings=findings, agent_id=agent_id, role=role)
    document["reviewer"]["runtime"] = runtime
    FINDINGS.validate_document(document)
    markdown = review_markdown(head, model, findings=findings, runtime=runtime)
    FINDINGS.check_pair(markdown, document)
    review.write_text(markdown, encoding="utf-8")
    candidates.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return review, candidates


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def blob_sha256(root: Path, revision: str, path: str) -> str:
    """Git の blob から求めた SHA-256。成果の期待値を実装の写しにしないために使う。"""
    data = subprocess.run(
        ["git", "-C", str(root), "cat-file", "blob", f"{revision}:{path}"],
        check=True,
        capture_output=True,
    ).stdout
    return hashlib.sha256(data).hexdigest()


def init_repo(path: Path) -> None:
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    git(path, "config", "user.name", "Fixture")
    git(path, "config", "user.email", "fixture@example.invalid")


class FakeGitHub:
    """PR の状態・コメント・マージを持つ偽の gh。head は bare remote の branch から読む。"""

    def __init__(self, remote: Path) -> None:
        self.remote = remote
        self.state = "open"
        self.merged = False
        self.merged_head: str | None = None
        self.merged_at: str | None = None
        # REST の mergeable・mergeable_state。テストが競合（False・dirty）や計算中（None）に書き換える
        self.mergeable: bool | None = True
        self.mergeable_state: str | None = "clean"
        self.comments: list[dict[str, Any]] = []
        self.calls: list[list[str]] = []
        # gh pr view --json headRefOid,statusCheckRollup が返すチェック一覧。テストが書き換える
        self.check_rollup: list[dict[str, Any]] = []
        # チェック一覧の読み取りに応答した回数（延長の判定が必須チェックを実際に読んだかを確かめる）
        self.check_reads = 0
        self._next_id = 1000

    def head(self) -> str:
        if self.merged_head is not None:
            return self.merged_head
        return git(self.remote, "rev-parse", f"refs/heads/{BRANCH}")

    def post_record(self, record: dict[str, Any], body: str = "### レビュー状況\n記録のテスト\n") -> int:
        self._next_id += 1
        self.comments.append(
            {
                "id": self._next_id,
                "body": RECORDS.compose_comment(record, body),
                "user": {"login": "usaturn"},
                "author_association": "OWNER",
                "created_at": LOOP.now(),
                "updated_at": LOOP.now(),
            }
        )
        return self._next_id

    def merge(self) -> None:
        self.merged_head = self.head()
        self.state = "closed"
        self.merged = True
        self.merged_at = LOOP.now()

    def runner(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        args = list(argv)
        self.calls.append(args)
        pulls = f"repos/{REPOSITORY}/pulls/{NUMBER}"
        comments = f"repos/{REPOSITORY}/issues/{NUMBER}/comments"
        # GitHub の API はリポジトリ名の大文字小文字を区別せず、応答には正式な名前を返す
        if args[:2] == ["gh", "api"] and args[-1].lower() == pulls.lower() and len(args) == 3:
            body = {
                "number": NUMBER,
                "html_url": PR_URL,
                "state": self.state,
                "merged": self.merged,
                "merged_at": self.merged_at,
                "mergeable": self.mergeable,
                "mergeable_state": self.mergeable_state,
                "head": {"sha": self.head(), "ref": BRANCH},
                "base": {"ref": "main", "repo": {"full_name": REPOSITORY}},
            }
            return subprocess.CompletedProcess(args, 0, json.dumps(body), "")
        if args[:2] == ["gh", "api"] and len(args) == 3:
            endpoint = args[-1]
            commit_prefix = f"repos/{REPOSITORY}/commits/"
            compare_prefix = f"repos/{REPOSITORY}/compare/"
            if endpoint.lower().startswith(commit_prefix.lower()):
                return self._commit(args, endpoint[len(commit_prefix) :])
            if endpoint.lower().startswith(compare_prefix.lower()):
                return self._compare(args, endpoint[len(compare_prefix) :])
        if (
            args[:2] == ["gh", "api"]
            and args[-1].lower() == comments.lower()
            and "--paginate" in args
            and "--slurp" in args
        ):
            return subprocess.CompletedProcess(args, 0, json.dumps([self.comments]), "")
        if args[:2] == ["gh", "api"] and len(args) == 3:
            for comment in self.comments:
                endpoint = f"repos/{REPOSITORY}/issues/comments/{comment['id']}"
                if args[-1].lower() == endpoint.lower():
                    return subprocess.CompletedProcess(args, 0, json.dumps(comment), "")
        if (
            args[:3] == ["gh", "pr", "view"]
            and len(args) == 8
            and args[3] == str(NUMBER)
            and args[4] == "--repo"
            and args[5].lower() == REPOSITORY.lower()
            and args[6] == "--json"
        ):
            fields = set(args[7].split(","))
            check_data: dict[str, Any] = {}
            if "headRefOid" in fields:
                check_data["headRefOid"] = self.head()
            if "statusCheckRollup" in fields:
                self.check_reads += 1
                check_data["statusCheckRollup"] = self.check_rollup
            return subprocess.CompletedProcess(args, 0, json.dumps(check_data), "")
        return subprocess.CompletedProcess(args, 2, "", f"fake gh does not support {args}")

    def _commit(self, args: list[str], sha: str) -> subprocess.CompletedProcess[str]:
        """repos/<repo>/commits/<sha>。親は bare remote の git rev-list --parents から作る。"""
        result = subprocess.run(
            ["git", "-C", str(self.remote), "rev-list", "--parents", "-n", "1", sha],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            return subprocess.CompletedProcess(args, 2, "", f"fake gh: commit {sha} not found")
        commit, *parents = result.stdout.split()
        body = {"sha": commit, "parents": [{"sha": parent} for parent in parents]}
        return subprocess.CompletedProcess(args, 0, json.dumps(body), "")

    def _compare(self, args: list[str], refs: str) -> subprocess.CompletedProcess[str]:
        """repos/<repo>/compare/<base>...<head>。status は git merge-base --is-ancestor から求める。"""
        base, separator, head = refs.partition("...")

        def resolve(ref: str) -> str | None:
            result = subprocess.run(
                ["git", "-C", str(self.remote), "rev-parse", "--verify", f"{ref}^{{commit}}"],
                capture_output=True,
                text=True,
                check=False,
            )
            return result.stdout.strip() if result.returncode == 0 else None

        def ancestor(a: str, b: str) -> bool:
            return (
                subprocess.run(
                    ["git", "-C", str(self.remote), "merge-base", "--is-ancestor", a, b],
                    capture_output=True,
                    check=False,
                ).returncode
                == 0
            )

        base_sha, head_sha = resolve(base), resolve(head)
        if not separator or base_sha is None or head_sha is None:
            return subprocess.CompletedProcess(args, 2, "", f"fake gh: compare {refs} not found")
        if base_sha == head_sha:
            status = "identical"
        elif ancestor(base_sha, head_sha):
            status = "ahead"
        elif ancestor(head_sha, base_sha):
            status = "behind"
        else:
            status = "diverged"
        return subprocess.CompletedProcess(args, 0, json.dumps({"status": status}), "")


@dataclass
class LoopEnv:
    root: Path
    parent: Path
    remote: Path
    work: Path
    tmp_root: Path
    github: Any
    gh: FakeGitHub
    run_dirs: list[Path] = field(default_factory=list[Path])

    @property
    def review_dir(self) -> Path:
        return self.parent / "reviews" / "usaturn" / "maatlog-poc" / f"#{NUMBER}-feature-demo"

    def push(self, message: str) -> str:
        """PR の branch に commit を 1 つ足して bare remote に push する。"""
        (self.work / "change.txt").write_text(message + "\n", encoding="utf-8")
        git(self.work, "add", "change.txt")
        git(self.work, "commit", "-qm", message)
        git(self.work, "push", "-q", str(self.remote), f"HEAD:refs/heads/{BRANCH}")
        return git(self.work, "rev-parse", "HEAD")

    def merge_base_into_feature(self) -> str:
        """main に commit を足し、feature へ --no-ff で merge して push する。merge commit の SHA を返す。"""
        git(self.work, "switch", "-q", "main")
        (self.work / "base-change.txt").write_text("base の変更\n", encoding="utf-8")
        git(self.work, "add", "base-change.txt")
        git(self.work, "commit", "-qm", "base の変更")
        git(self.work, "push", "-q", str(self.remote), "HEAD:refs/heads/main")
        git(self.work, "switch", "-q", "feature")
        git(self.work, "merge", "--no-ff", "-q", "-m", "base を取り込む", "main")
        git(self.work, "push", "-q", str(self.remote), f"HEAD:refs/heads/{BRANCH}")
        return git(self.work, "rev-parse", "HEAD")

    def base(self) -> str:
        return git(self.remote, "rev-parse", "refs/heads/main")

    def place_review(
        self,
        head: str,
        model: str = "alpha",
        *,
        commit: bool = False,
        findings: int = 0,
        runtime: str = "pi",
        agent_id: str = "alpha",
        role: str = "inspect",
    ) -> tuple[Path, Path]:
        return write_pair(
            self.review_dir,
            model,
            head,
            self.base(),
            commit=commit,
            findings=findings,
            runtime=runtime,
            agent_id=agent_id,
            role=role,
        )

    @property
    def template(self) -> Path:
        return self.root / "agent-runner.toml"

    def tool_commit(self) -> str:
        """最後に start した run の tool_commit。まだ run が無ければ親の HEAD。"""
        if self.run_dirs:
            saved = json.loads((self.run_dirs[-1] / "run.json").read_text(encoding="utf-8"))
            return str(saved["tool_commit"])
        return git(self.parent, "rev-parse", "HEAD")

    def pinned(self) -> bool:
        """最後に start した run がレビュー用 checkout を固定しているか。"""
        if not self.run_dirs:
            return False
        return (
            json.loads((self.run_dirs[-1] / "run.json").read_text(encoding="utf-8")).get("pinned_review_tools") is True
        )

    def reviewers(
        self,
        behaviors: dict[str, str | list[str]],
        *,
        findings: int = 0,
        runtimes: Mapping[str, str] | None = None,
        old_helpers: Collection[str] = (),
    ) -> ReviewerAdapter:
        """現在の HEAD を対象にした偽のレビュアー（agent_id → success・failed・crash、または起動ごとの列）。"""
        head = self.gh.head()
        commit = self.tool_commit()
        pinned = self.pinned()
        skill_sha256 = blob_sha256(self.parent, commit, ".agents/skills/pr-review/SKILL.md") if pinned else None
        agents: dict[str, Any] = {}
        for agent, behavior in behaviors.items():
            model = f"{agent}-model"
            runtime = (runtimes or {}).get(agent, "pi")
            review = self.review_dir / f"{model}.md"
            document = candidates_document(head, self.base(), model, review.name, findings=findings, agent_id=agent)
            document["reviewer"]["runtime"] = runtime
            if skill_sha256 is not None:
                document["skill"]["sha256"] = skill_sha256
                document["reviewer"]["provenance"]["skills"][0]["sha256"] = skill_sha256
            agents[agent] = {
                "behavior": behavior,
                "review_file": str(review),
                "findings_file": str(self.review_dir / "findings" / f"{model}-{head[:12]}.json"),
                "document": document,
                "markdown": review_markdown(head, model, findings=findings, runtime=runtime),
                "old_helper": agent in old_helpers,
                "run_record": {
                    "schema": "review-findings/v2",
                    "kind": "review_run",
                    "pr": document["pr"],
                    "review_kind": "pr_head",
                    "mode": "Initial",
                    "pr_head": head,
                    "reviewed_head": head,
                    "base": document["base"],
                    "reviewer": {key: document["reviewer"][key] for key in ("model", "runtime", "provenance")},
                    "inputs": {
                        "diff": {"added": 1, "binary": 0, "deleted": 0, "files": 1},
                        "previous_review": None,
                        "records": {"decisions": {}, "sha256": "0" * 64},
                        "request": None,
                    },
                    "status": "success",
                    "failed_at": None,
                    "reason": None,
                    "outputs": None,
                    "timing": {
                        "started_at": "2026-11-21T13:07:47Z",
                        "finished_at": "2026-11-21T13:28:21Z",
                        "prepare_seconds": 1.0,
                        "review_seconds": 1.0,
                        "save_seconds": 0.1,
                        "cleanup_seconds": 0.1,
                        "total_seconds": 2.2,
                    },
                    "runner": None,
                },
            }
        scenario = self.root / f"scenario-{head[:12]}.json"
        scenario.write_text(
            json.dumps(
                {
                    "repository": REPOSITORY,
                    "number": NUMBER,
                    "copies": str(self.root / "copies"),
                    "agents": agents,
                    "tool_commit": commit,
                    "pinned": pinned,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return ReviewerAdapter(scenario)

    def start(
        self,
        argument: str = f"#{NUMBER}",
        *,
        pinned: bool = False,
        controller_runtime: str = "claude-code",
        controller_model: str | None = PLANNER_MODEL,
        **options: Any,
    ) -> dict[str, Any]:
        """controller_model=None は、モデルを申告しない司令塔（agy など）の start。"""
        result: dict[str, Any] = LOOP.start(
            argument,
            controller_model=controller_model,
            controller_runtime=controller_runtime,
            github=self.github,
            parent_root=self.parent,
            tool_root=self.parent,
            pin_review_tools=pinned,
            **{"template": self.template, **options},
        )
        self.run_dirs.append(Path(result["run_dir"]))
        return result


def seat(head: str, name: str = "alpha", *, rerun: bool = True) -> dict[str, Any]:
    return {
        "review_file": name,
        "model": name,
        "runtime": "pi",
        "file_head": head[:12],
        "mode": "Initial",
        "rerun": rerun,
        "merge_recommendation": "Request changes",
    }


def decision(ref: str, state: str, change: str, **extra: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "id": ref,
        "sources": [ref],
        "summary": f"{ref} の判断",
        "locations": ["change.txt:1"],
        "state": state,
        "change": change,
        "severity": "High" if state in {"fix", "resolved"} else "Medium",
        "pr_relation": "introduced",
        "reason": "H: 現行で成立する" if state == "fix" else "テストの判断",
    }
    if state == "skip":
        value["revisit_when"] = "利用経路が変わったとき"
    value.update(extra)
    return value


def round_record(
    round_: int,
    head: str,
    outcome: str,
    decisions: list[dict[str, Any]],
    *,
    commit: str | None = None,
    stop_reason: str | None = None,
    seats: list[dict[str, Any]] | None = None,
    controller: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """controller は run.json の controller（runtime・model）。省略は env.start の既定の司令塔。"""
    planner_model = str(controller["model"]) if controller is not None else PLANNER_MODEL
    record: dict[str, Any] = {
        "schema": "review-records/v1",
        "pr": {"repository": REPOSITORY, "number": NUMBER},
        "round": round_,
        "reviewed_head": head,
        "recorded_at": "2026-10-08T15:00:00Z",
        "planner": {
            "model": planner_model,
            "runtime": str(controller["runtime"]) if controller is not None else "claude-code",
            "agent_id": RECORDS.agent_id_for(planner_model),
        },
        "seats": seats if seats is not None else [seat(head)],
        "decisions": decisions,
        "outcome": outcome,
    }
    if commit is not None:
        record["commit"] = commit
    if stop_reason is not None:
        record["stop_reason"] = stop_reason
    RECORDS.validate_record(record)
    return record


def finalize_result(
    path: Path,
    outcome: str,
    *,
    merged: bool,
    round_: int,
    comment_id: int | None = None,
    stop_reason: str | None = None,
) -> Path:
    value: dict[str, Any] = {"outcome": outcome, "merged": merged, "issues": [], "round": round_}
    if comment_id is not None:
        value["comment"] = {"comment_id": comment_id}
    if stop_reason is not None:
        value["stop_reason"] = stop_reason
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


# 偽のレビュアー。runner が起動する実行ファイルで、scenario の指示どおりに pr-review の complete と同じ形の
# payload と成果 2 件（または失敗の payload）を書く。依頼文の JSON ブロックから records_comments を読んで写しを残し、
# ブロック自体も <agent>.parameters.json に写す。
REVIEWER_PROGRAM = r"""
import hashlib, json, pathlib, re, shutil, sys
request = json.load(sys.stdin)
receipt_path, scenario_path = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
scenario = json.loads(scenario_path.read_text(encoding="utf-8"))
agent = request["agent_id"]
block = re.search(r"```json\n(.*?)\n```", request["prompt"], re.DOTALL)
parameters = json.loads(block.group(1))
copies = pathlib.Path(scenario["copies"])
copies.mkdir(exist_ok=True)
shutil.copyfile(parameters["records_comments"], copies / f"{agent}.json")
(copies / f"{agent}.parameters.json").write_text(block.group(1), encoding="utf-8")
spec = scenario["agents"][agent]
behavior = spec["behavior"]
if isinstance(behavior, list):
    # 起動ごとに次の振る舞い（最後の値を使い続ける）。再実行の 1 回目と 2 回目を分ける
    counter = copies / f"{agent}.launches"
    launches = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(launches + 1))
    behavior = behavior[min(launches, len(behavior) - 1)]
if isinstance(behavior, dict):
    # stdout 空・指定の stderr・指定の終了コードで、receipt を書かずに終わる（起動前の失敗を模す）
    sys.stdout.write(behavior.get("stdout", ""))
    sys.stderr.write(behavior.get("stderr", ""))
    sys.exit(behavior.get("exit", 1))
if behavior == "crash":
    sys.exit(3)  # receipt を書かずに異常終了する（runner の失敗）

def save_artifacts():
    review = pathlib.Path(spec["review_file"])
    candidates = pathlib.Path(spec["findings_file"])
    candidates.parent.mkdir(parents=True, exist_ok=True)
    document = spec["document"]
    if behavior == "missing_tools_other_skill":
        document["skill"]["sha256"] = "1" * 64
        document["reviewer"]["provenance"]["skills"][0]["sha256"] = "1" * 64
    document["reviewer"]["provenance"].update(
        {key: request[key] for key in ("run_id", "request_id", "agent_id", "role")}
    )
    review.write_text(spec["markdown"], encoding="utf-8")
    candidates.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return review, candidates, document

if behavior == "saved_then_crash":
    save_artifacts()
    sys.exit(3)  # 成果を保存した後に receipt を書かずに終わる（応答を失った失敗）
saved = None
if behavior == "saved_then_failed":
    # 成果を保存した後、cleanup で失敗して payload を failed にする。receipt は success・終了コード 0
    saved = save_artifacts()
payload = {key: request[key] for key in ("run_id", "request_id", "agent_id", "role")}
payload.update(schema_version=1, repository=scenario["repository"], pr_number=scenario["number"],
               pr_head=parameters["pr_head"], reviewed_head=parameters["pr_head"])
if behavior in ("success", "missing_status", "missing_status_bad_hash", "missing_status_and_tools",
                "missing_tools_other_skill"):
    review, candidates, document = save_artifacts()
    payload.update(status="success", review_file=str(review), findings_file=str(candidates),
                   active_findings=len(document["findings"]), cleanup="success", cleanup_details={},
                   retained_paths=None, reason=None, reviewer=document["reviewer"],
                   timing=document["timing"], save_seconds=0.1, cleanup_seconds=0.1, total_seconds=60.2)
    if scenario.get("pinned") and not spec.get("old_helper"):
        payload["review_tools"] = {"commit": scenario["tool_commit"], "worktree": request["work_dir"]}
    if behavior != "success":
        if behavior.startswith("missing_status"):
            del payload["status"]
        if behavior in ("missing_status_and_tools", "missing_tools_other_skill"):
            payload.pop("review_tools", None)
        run_record = spec["run_record"]
        request_path = pathlib.Path(request["work_dir"]).parent / "request.json"
        run_record["inputs"]["request"] = {
            "deadline_seconds": request["deadline_seconds"],
            "sha256": hashlib.sha256(request_path.read_bytes()).hexdigest(),
        }
        run_record["reviewer"]["provenance"] = document["reviewer"]["provenance"]
        by_severity = dict.fromkeys(("critical", "high", "info", "low", "medium"), 0)
        for finding in document["findings"]:
            by_severity[finding["severity"].lower()] += 1
        run_record["outputs"] = {
            "active_findings": len(document["findings"]),
            "by_severity": by_severity,
            "findings_file": f"findings/{candidates.name}",
            "findings_sha256": ("0" * 64 if behavior == "missing_status_bad_hash"
                                else hashlib.sha256(candidates.read_bytes()).hexdigest()),
            "review_file": review.name,
            "review_sha256": hashlib.sha256(review.read_bytes()).hexdigest(),
            "unverified": len(document["unverified_candidates"]),
        }
        runs = review.parent / "runs"
        runs.mkdir(exist_ok=True)
        record_path = runs / f"20261121T130747Z-{agent}-{request['request_id'][:8]}.json"
        record_path.write_text(json.dumps(run_record, ensure_ascii=False), encoding="utf-8")
        payload["run_record"] = str(record_path)
elif saved is not None:
    review, candidates, document = saved
    payload.update(status="failed", review_file=str(review), findings_file=str(candidates),
                   active_findings=len(document["findings"]), cleanup="failed", cleanup_details={},
                   retained_paths=None, reason="テスト: 成果の保存後に cleanup で失敗した",
                   reviewer=document["reviewer"], timing=document["timing"],
                   save_seconds=0.1, cleanup_seconds=None, total_seconds=60.1)
else:
    payload.update(status="failed", review_file=None, findings_file=None, active_findings=None,
                   cleanup="not_attempted", cleanup_details={}, retained_paths=None,
                   reason="テスト: 依頼の途中で止まった", reviewer=None, timing=None,
                   save_seconds=None, cleanup_seconds=None, total_seconds=None)
receipt = {key: request[key] for key in ("schema_version", "run_id", "request_id", "agent_id", "role")}
receipt.update(status="success", payload=payload)
receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
"""


class ReviewerAdapter:
    """tools.agent_runner の Adapter。REVIEWER_PROGRAM を起動する。"""

    def __init__(self, scenario: Path) -> None:
        from tools.agent_runner.adapters import Capabilities

        self.capabilities = Capabilities()
        self.scenario = scenario
        self.launched: list[str] = []
        # 起動した担当ごとの子の環境（担当, 何回目の起動か）。値は記録に写さないテスト専用の観測
        self.environments: dict[tuple[str, int], dict[str, str]] = {}

    def __call__(self, runtime: str) -> ReviewerAdapter:
        return self

    def prepare(self, context: Any) -> Any:
        from tools.agent_runner.adapters import LaunchSpec

        agent = context.request.agent_id
        self.launched.append(agent)
        launch = 1 + sum(1 for name, _ in self.environments if name == agent)
        self.environments[(agent, launch)] = dict(context.environment or {})
        return LaunchSpec(
            argv=(sys.executable, "-c", REVIEWER_PROGRAM, str(context.receipt_path), str(self.scenario)),
            stdin=context.request.model_dump_json().encode(),
        )

    def collect(self, context: Any, stdout_path: Path, stderr_path: Path) -> Any:
        from tools.agent_runner.adapters import AdapterOutcome
        from tools.agent_runner.models import Identity, Receipt

        return AdapterOutcome(
            Receipt.model_validate_json(context.receipt_path.read_bytes()),
            Identity(model=context.agent.model, session_id=f"fake-{context.request.agent_id}"),
        )


TEST_TEMPLATE = """
schema_version = 1

[agents.alpha]
runtime = "pi"
command = ["fake-alpha"]
model = "alpha-model"

[agents.beta]
runtime = "claude-code"
command = ["fake-beta"]
model = "beta-model"

[roles.inspect]
writes = false
deadline_seconds = 60
result_shape = "json"

[roles.implement]
writes = true
deadline_seconds = 60
result_shape = "json"

[roles.self-review]
writes = false
deadline_seconds = 60
result_shape = "json"

[roles.fix-check]
writes = false
deadline_seconds = 60
result_shape = "json"

[workflows.review.assignments.inspect]
agents = ["alpha", "beta"]

[workflows.fix.assignments.implement]
agents = ["alpha"]

[workflows.fix.assignments.self-review]
agents = ["self"]

[workflows.fix.assignments.fix-check]
agents = ["self"]
"""


@dataclass(frozen=True)
class Kit:
    """テストから使う補助（importlib モードでは conftest を名前で import できないので fixture で渡す）。"""

    repository: str = REPOSITORY
    number: int = NUMBER
    branch: str = BRANCH
    records: Any = RECORDS

    @staticmethod
    def git(root: Path, *args: str) -> str:
        return git(root, *args)

    @staticmethod
    def seat(head: str, name: str = "alpha", *, rerun: bool = True) -> dict[str, Any]:
        return seat(head, name, rerun=rerun)

    @staticmethod
    def decision(ref: str, state: str, change: str, **extra: Any) -> dict[str, Any]:
        return decision(ref, state, change, **extra)

    @staticmethod
    def round_record(
        round_: int, head: str, outcome: str, decisions: list[dict[str, Any]], **extra: Any
    ) -> dict[str, Any]:
        return round_record(round_, head, outcome, decisions, **extra)

    @staticmethod
    def finalize_result(
        path: Path,
        outcome: str,
        *,
        merged: bool,
        round_: int,
        comment_id: int | None = None,
        stop_reason: str | None = None,
    ) -> Path:
        return finalize_result(
            path, outcome, merged=merged, round_=round_, comment_id=comment_id, stop_reason=stop_reason
        )


@pytest.fixture
def kit() -> Kit:
    return Kit()


# 偽の herdr。受け取った引数を FAKE_HERDR_LOG に 1 行ずつ追記し、FAKE_HERDR_MODE（ok・hang）に従って終わる。
# hang は自分で待つ 1 つのプロセスなので、subprocess.run の期限切れの kill で止まる
HERDR_PROGRAM = r"""
import json, os, sys, time
with open(os.environ["FAKE_HERDR_LOG"], "a", encoding="utf-8") as stream:
    stream.write(json.dumps(sys.argv[1:]) + "\n")
mode = os.environ.get("FAKE_HERDR_MODE", "ok")
if mode == "hang":
    time.sleep(60)
"""


@dataclass(frozen=True)
class FakeHerdr:
    log: Path
    monkeypatch: pytest.MonkeyPatch

    def calls(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def set_mode(self, mode: str) -> None:
        self.monkeypatch.setenv("FAKE_HERDR_MODE", mode)


@pytest.fixture(autouse=True)
def no_herdr(monkeypatch: pytest.MonkeyPatch) -> None:
    # Herdr のペインの中（HERDR_ENV=1）では、herdr が利用者のセッションにつながっていて、start が実際のペインの
    # 名前を変える。loop のテストからは外し、名前を変えるテストだけが偽の herdr を置いて設定し直す
    monkeypatch.delenv("HERDR_ENV", raising=False)
    monkeypatch.delenv("HERDR_PANE_ID", raising=False)


@pytest.fixture
def fake_herdr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeHerdr:
    """PATH の先頭に偽の herdr を置く。HERDR_ENV・HERDR_PANE_ID は各テストが設定する。"""
    directory = tmp_path / "herdr-bin"
    directory.mkdir()
    program = directory / "herdr"
    program.write_text(f"#!{sys.executable}\n{HERDR_PROGRAM}", encoding="utf-8")
    program.chmod(0o755)
    log = tmp_path / "herdr-calls.jsonl"
    monkeypatch.setenv("FAKE_HERDR_LOG", str(log))
    monkeypatch.setenv("PATH", f"{directory}{os.pathsep}{os.environ['PATH']}")
    return FakeHerdr(log, monkeypatch)


@pytest.fixture
def loop() -> Any:
    return LOOP


@pytest.fixture
def env(tmp_path: Path) -> LoopEnv:
    parent = tmp_path / "parent"
    init_repo(parent)
    git(parent, "remote", "add", "origin", f"https://github.com/{REPOSITORY}.git")
    (parent / ".gitignore").write_text("/reviews/\n", encoding="utf-8")
    (parent / "README.md").write_text("tool root\n", encoding="utf-8")
    git(parent, "add", ".gitignore", "README.md")
    git(parent, "commit", "-qm", "tool root")
    remote = tmp_path / "pr.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    work = tmp_path / "pr-work"
    init_repo(work)
    (work / "change.txt").write_text("base\n", encoding="utf-8")
    git(work, "add", "change.txt")
    git(work, "commit", "-qm", "base")
    git(work, "push", "-q", str(remote), "HEAD:refs/heads/main")
    git(work, "switch", "-q", "-c", "feature")
    tmp_root = tmp_path / "tmp"
    tmp_root.mkdir()
    gh = FakeGitHub(remote)
    environment = LoopEnv(
        root=tmp_path,
        parent=parent,
        remote=remote,
        work=work,
        tmp_root=tmp_root,
        github=LOOP.GitHub(gh.runner),
        gh=gh,
    )
    environment.push("PR の変更")
    (tmp_path / "agent-runner.toml").write_text(TEST_TEMPLATE, encoding="utf-8")
    return environment
