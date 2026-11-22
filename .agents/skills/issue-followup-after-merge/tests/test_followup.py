"""Exercise followup.py survey, register, and recheck against real Git checkouts and a gh boundary double."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tools.test_support.repos import WORKSPACE_REPO, Workspace, create_workspace

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "followup.py"
PR_FORMAT_SCRIPT = SCRIPT.parents[3] / "scripts" / "pr_format.py"


@dataclass(frozen=True, slots=True)
class RepoFixture:
    workspace: Workspace
    root: Path
    registry: Path
    state_path: Path


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)
    return result.stdout.strip()


def _commit_on_new_branch(repo: Path, branch: str, filename: str, content: str, message: str) -> str:
    _git(repo, "checkout", "-q", "-b", branch, "origin/main")
    (repo / filename).write_text(content, encoding="utf-8")
    _git(repo, "add", filename)
    _git(repo, "commit", "-qm", message)
    sha = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "--detach", "origin/main")
    return sha


@pytest.fixture
def repo(tmp_path: Path) -> RepoFixture:
    ws = create_workspace(tmp_path / "ws", projects=())
    return RepoFixture(
        workspace=ws,
        root=ws.root,
        registry=ws.registry,
        state_path=tmp_path / "state.json",
    )


@pytest.fixture
def gh_stub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[dict[str, Any]], None]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        "with open(os.environ['GH_CALL_LOG'], 'a', encoding='utf-8') as log:\n"
        "    log.write(' '.join(args) + '\\n')\n"
        "with open(os.environ['GH_FIXTURE'], 'r', encoding='utf-8') as fh:\n"
        "    fixture = json.load(fh)\n"
        "\n"
        "def opt_value(flag: str) -> str | None:\n"
        "    if flag in args:\n"
        "        idx = args.index(flag)\n"
        "        if idx + 1 < len(args):\n"
        "            return args[idx + 1]\n"
        "    return None\n"
        "\n"
        "def pick_fields(obj: dict, fields: list[str] | None) -> dict:\n"
        "    if not fields:\n"
        "        return obj\n"
        "    return {k: obj[k] for k in fields if k in obj}\n"
        "\n"
        "json_spec = opt_value('--json')\n"
        "fields = json_spec.split(',') if json_spec else None\n"
        "if args[:2] == ['issue', 'view']:\n"
        "    if '--repo' not in args:\n"
        "        sys.exit(64)\n"
        "    print(json.dumps(pick_fields(fixture['issue'], fields)))\n"
        "elif args[:2] == ['pr', 'view']:\n"
        "    if '--repo' not in args or len(args) < 3:\n"
        "        sys.exit(64)\n"
        "    target = args[2].rstrip('/')\n"
        "    num = int(target.rsplit('/', 1)[-1])\n"
        "    match = next((p for p in fixture.get('prs', []) if p['number'] == num), None)\n"
        "    if match is None:\n"
        "        sys.stderr.write(f'PR #{num} not found\\n')\n"
        "        sys.exit(1)\n"
        "    print(json.dumps(pick_fields(match, fields)))\n"
        "elif args[:2] == ['pr', 'list']:\n"
        "    if '--repo' not in args:\n"
        "        sys.exit(64)\n"
        "    state_filter = opt_value('--state') or 'open'\n"
        "    head_filter = opt_value('--head')\n"
        "    limit = int(opt_value('--limit') or '30')\n"
        "    prs = fixture.get('prs', [])\n"
        "    if state_filter != 'all':\n"
        "        prs = [p for p in prs if p['state'].lower() == state_filter.lower()]\n"
        "    if head_filter is not None:\n"
        "        prs = [p for p in prs if p['headRefName'] == head_filter]\n"
        "    prs = prs[:limit]\n"
        "    print(json.dumps([pick_fields(p, fields) for p in prs]))\n"
        "elif args[:1] == ['api']:\n"
        "    method = (opt_value('-X') or opt_value('--method') or 'GET').upper()\n"
        "    if method in ('POST', 'PATCH', 'PUT', 'DELETE'):\n"
        "        print('{}')\n"
        "    else:\n"
        "        endpoint = next((a for a in args[1:] if not a.startswith('-')), '')\n"
        "        if endpoint.endswith('/timeline'):\n"
        "            print(json.dumps(fixture.get('timeline', [])))\n"
        "        elif endpoint.endswith('/comments'):\n"
        "            print(json.dumps(fixture.get('comments', [])))\n"
        "        else:\n"
        "            sys.exit(64)\n"
        "elif args[:2] == ['issue', 'comment']:\n"
        "    if '--repo' not in args:\n"
        "        sys.exit(64)\n"
        "    body_file = opt_value('--body-file')\n"
        "    if body_file is not None:\n"
        "        with open(body_file, encoding='utf-8') as bf:\n"
        "            bf.read()\n"
        "    print(fixture.get('comment_url', f\"{fixture['issue']['url']}#issuecomment-1\"))\n"
        "elif args[:2] == ['issue', 'close']:\n"
        "    if '--repo' not in args:\n"
        "        sys.exit(64)\n"
        "    fixture['issue'].update(state='CLOSED', stateReason='COMPLETED')\n"
        "    with open(os.environ['GH_FIXTURE'], 'w', encoding='utf-8') as fh:\n"
        "        json.dump(fixture, fh)\n"
        "    print('')\n"
        "else:\n"
        "    sys.exit(64)\n",
        encoding="utf-8",
    )
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GH_CALL_LOG", str(tmp_path / "gh-calls.log"))
    fixture_path = tmp_path / "gh-fixture.json"
    monkeypatch.setenv("GH_FIXTURE", str(fixture_path))

    def _write(data: dict[str, Any]) -> None:
        fixture_path.write_text(json.dumps(data), encoding="utf-8")

    return _write


def _run_cli(repo: RepoFixture, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=repo.root,
        capture_output=True,
        text=True,
    )


def _parse_ns(text: str) -> Any:
    return json.loads(text, object_hook=lambda d: SimpleNamespace(**d))


def _run_survey(repo: RepoFixture, argument: str) -> Any:
    result = _run_cli(
        repo, "survey", "--state", str(repo.state_path), "--registry", str(repo.registry), "--", argument
    )
    assert result.returncode == 0, result.stderr
    return _parse_ns(result.stdout)


def _run_recheck(repo: RepoFixture) -> Any:
    result = _run_cli(repo, "recheck", "--state", str(repo.state_path))
    assert result.returncode == 0, result.stderr
    return _parse_ns(result.stdout)


def _run_finish(repo: RepoFixture, request: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    request_path = repo.state_path.parent / "finish-request.json"
    request_path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
    return _run_cli(repo, "finish", "--request", str(request_path))


def _read_call_log(tmp_path: Path) -> str:
    log_path = tmp_path / "gh-calls.log"
    return log_path.read_text(encoding="utf-8") if log_path.exists() else ""


def _wrote(log: str) -> bool:
    for line in log.splitlines():
        tokens = line.split()
        if tokens[:2] in (["issue", "comment"], ["issue", "close"]):
            return True
        if tokens[:1] == ["api"]:
            for idx, tok in enumerate(tokens[1:], start=1):
                if tok in ("-X", "--method") and idx + 1 < len(tokens):
                    if tokens[idx + 1].upper() in ("POST", "PATCH"):
                        return True
                elif tok.startswith("-X") and tok[2:].upper() in ("POST", "PATCH"):
                    return True
                elif tok.startswith("--method=") and tok.partition("=")[2].upper() in ("POST", "PATCH"):
                    return True
    return False


def _make_issue(
    number: int = 42,
    *,
    state: str = "OPEN",
    body: str = "Remaining tasks.",
    closed_by: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "number": number,
        "title": "Follow-up issue",
        "body": body,
        "state": state,
        "stateReason": "" if state == "OPEN" else "COMPLETED",
        "url": f"https://github.com/{WORKSPACE_REPO}/issues/{number}",
        "closedByPullRequestsReferences": closed_by or [],
    }


def _make_pr(
    number: int,
    *,
    state: str,
    head_ref: str,
    head_oid: str,
    commits: list[str],
    is_cross_repository: bool = False,
    title: str = "PR title",
    body: str = "",
    closing_issues: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "number": number,
        "title": title,
        "body": body,
        "state": state,
        "headRefName": head_ref,
        "headRefOid": head_oid,
        "baseRefName": "main",
        "isCrossRepository": is_cross_repository,
        "mergeCommit": {"oid": "0" * 40} if state == "MERGED" else None,
        "url": f"https://github.com/{WORKSPACE_REPO}/pull/{number}",
        "commits": [{"oid": oid} for oid in commits],
        "closingIssuesReferences": closing_issues or [],
    }


def test_branch_without_pr_commits_blocks_while_merged_pr_branch_is_ignored(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
) -> None:
    _git(repo.root, "checkout", "-q", "-b", "fix/issue-42-first", "origin/main")
    (repo.root / "a.txt").write_text("a\n", encoding="utf-8")
    _git(repo.root, "add", "a.txt")
    _git(repo.root, "commit", "-qm", "commit A")
    commit_a = _git(repo.root, "rev-parse", "HEAD")

    (repo.root / "b.txt").write_text("b\n", encoding="utf-8")
    _git(repo.root, "add", "b.txt")
    _git(repo.root, "commit", "-qm", "commit B")
    commit_b = _git(repo.root, "rev-parse", "HEAD")

    # ローカルの branch は A（PR の途中の commit）に置く
    _git(repo.root, "checkout", "-q", "--detach", "origin/main")
    _git(repo.root, "branch", "-f", "fix/issue-42-first", commit_a)
    # origin/main の先端から作っただけで commit が無い
    _git(repo.root, "branch", "fix/issue-42-second", "origin/main")

    gh_stub(
        {
            "issue": _make_issue(42),
            "prs": [
                _make_pr(
                    7,
                    state="MERGED",
                    head_ref="fix/issue-42-first",
                    head_oid=commit_b,
                    commits=[commit_a, commit_b],
                )
            ],
            "timeline": [],
            "comments": [],
        }
    )

    state = _run_survey(repo, "#42")
    by_name = {r.name: r.classification for r in state.resources if r.kind == "local_branch"}
    assert by_name == {"fix/issue-42-first": "merged", "fix/issue-42-second": "unknown"}
    assert state.route == "blocked"


def test_mentioned_only_merged_pr_does_not_switch_to_followup(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
) -> None:
    commit_c = _commit_on_new_branch(repo.root, "chore/cleanup", "c.txt", "c\n", "cleanup")
    _git(repo.root, "branch", "-D", "chore/cleanup")

    gh_stub(
        {
            "issue": _make_issue(42),
            "prs": [
                _make_pr(
                    9,
                    state="MERGED",
                    head_ref="chore/cleanup",
                    head_oid=commit_c,
                    commits=[commit_c],
                )
            ],
            "timeline": [
                {
                    "event": "cross-referenced",
                    "source": {
                        "type": "issue",
                        "issue": {
                            "number": 9,
                            "repository": {"full_name": WORKSPACE_REPO},
                            "pull_request": {"html_url": f"https://github.com/{WORKSPACE_REPO}/pull/9"},
                        },
                    },
                }
            ],
            "comments": [],
        }
    )

    state = _run_survey(repo, "#42")
    assert state.route == "initial"
    assert state.mentioned_prs == [9]


def test_register_refuses_a_resource_that_existed_at_survey(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
    tmp_path: Path,
) -> None:
    commit_a = _commit_on_new_branch(repo.root, "fix/issue-42-first", "a.txt", "a\n", "commit A")
    _git(repo.root, "branch", "-D", "fix/issue-42-first")

    other_worktree = tmp_path / "agent-other"
    _git(repo.root, "worktree", "add", "-q", "-b", "fix/issue-42-other", str(other_worktree), "origin/main")

    gh_stub(
        {
            "issue": _make_issue(42, closed_by=[{"number": 7, "url": f"https://github.com/{WORKSPACE_REPO}/pull/7"}]),
            "prs": [
                _make_pr(
                    7,
                    state="MERGED",
                    head_ref="fix/issue-42-first",
                    head_oid=commit_a,
                    commits=[commit_a],
                )
            ],
            "timeline": [],
            "comments": [],
        }
    )

    state = _run_survey(repo, "#42")
    assert state.route == "blocked"
    assert any(r.kind == "worktree" and Path(r.name) == other_worktree.resolve() for r in state.resources)

    result = _run_cli(repo, "register", "--state", str(repo.state_path), "--worktree", str(other_worktree))
    assert result.returncode == 2
    assert "error" in json.loads(result.stdout)
    assert json.loads(repo.state_path.read_text(encoding="utf-8"))["own"] == {
        "worktrees": [],
        "branches": [],
        "claim_sha": None,
    }
    assert _run_recheck(repo).verdict == "blocked"


def _setup_merged_followup(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
) -> tuple[dict[str, Any], str]:
    commit_a = _commit_on_new_branch(repo.root, "fix/issue-42-first", "a.txt", "a\n", "commit A")
    _git(repo.root, "branch", "-D", "fix/issue-42-first")
    fixture: dict[str, Any] = {
        "issue": _make_issue(42, closed_by=[{"number": 7, "url": f"https://github.com/{WORKSPACE_REPO}/pull/7"}]),
        "prs": [
            _make_pr(
                7,
                state="MERGED",
                head_ref="fix/issue-42-first",
                head_oid=commit_a,
                commits=[commit_a],
            )
        ],
        "timeline": [],
        "comments": [],
    }
    gh_stub(fixture)
    state = _run_survey(repo, "#42")
    assert state.route == "followup"
    return fixture, commit_a


def _base_finish_request(repo: RepoFixture, *, close: bool, verified: bool = True) -> dict[str, Any]:
    return {
        "state": str(repo.state_path),
        "items": [{"title": "Verify output", "kind": "verify", "status": "done", "evidence": "pytest passed"}],
        "acceptance": [
            {
                "criterion": "All checks pass",
                "status": "verified" if verified else "unverified",
                "evidence": "pytest passed" if verified else "未確認",
            }
        ],
        "options": [],
        "prs": [],
        "next": None,
        "close": close,
    }


def _closing_issue(number: int) -> dict[str, Any]:
    return {"number": number, "url": f"https://github.com/{WORKSPACE_REPO}/issues/{number}"}


def _render_pr_body(tmp_path: Path, *, title: str, refs_target: bool = False, mentions_target: bool = False) -> str:
    issues = [{"repository": WORKSPACE_REPO, "number": 41, "relation": "closes"}]
    if refs_target:
        issues.append({"repository": WORKSPACE_REPO, "number": 42, "relation": "refs"})
    data = {
        "repository": WORKSPACE_REPO,
        "title": title,
        "summary": "作業用 worktree を追加する。",
        "issues": issues,
        "checks": [
            {
                "id": "studio",
                "kind": "acceptance",
                "issues": [{"repository": WORKSPACE_REPO, "number": 41}],
                "target": "既存の作業環境と併用できる",
                "status": "not_run",
                "result": None,
                "evidence": None,
                "head": None,
                "head_unknown_reason": None,
                "reason": "#42 未完了" if mentions_target else "環境未準備",
                "next_step": "準備後に確認する",
            }
        ],
        "remaining": [
            {
                "description": f"残件は {WORKSPACE_REPO}#42 (https://github.com/{WORKSPACE_REPO}/issues/42)",
                "reason": None,
                "next_step": None,
                "evidence": None,
                "head": None,
                "tracking": None,
            }
        ]
        if mentions_target
        else [],
        "details": "既存の作業環境はそのまま残す。",
        "current_head": None,
    }
    input_path, output_path = tmp_path / "pr-input.json", tmp_path / "pr-body.md"
    input_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    subprocess.run(
        [sys.executable, str(PR_FORMAT_SCRIPT), "render", "--input", str(input_path), "--output", str(output_path)],
        check=True,
    )
    return output_path.read_text(encoding="utf-8")


def test_mention_only_open_pr_stops_no_stage_even_from_a_legacy_state(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
    tmp_path: Path,
) -> None:
    title = "Studio worktree setup (see also #42)"
    pr = _make_pr(
        13,
        state="OPEN",
        head_ref="feat/issue-41-studio-worktree",
        head_oid="1" * 40,
        commits=["1" * 40],
        title=title,
        body=_render_pr_body(tmp_path, title=title, mentions_target=True),
        closing_issues=[_closing_issue(41)],
    )
    gh_stub(
        {
            "issue": _make_issue(),
            "prs": [pr],
            "timeline": [
                {
                    "event": "cross-referenced",
                    "source": {
                        "type": "issue",
                        "issue": {
                            "number": pr["number"],
                            "repository": {"full_name": WORKSPACE_REPO},
                            "pull_request": {"html_url": pr["url"]},
                        },
                    },
                }
            ],
        }
    )

    state = _run_survey(repo, "#42")
    assert state.route == "initial"
    assert state.open_prs == []
    assert state.mentioned_prs == [13]

    legacy_state = json.loads(repo.state_path.read_text(encoding="utf-8"))
    legacy_state["route"] = "open_pr"
    legacy_state["open_prs"] = [
        {
            "number": pr["number"],
            "title": pr["title"],
            "url": pr["url"],
            "head_ref_name": pr["headRefName"],
            "head_ref_oid": pr["headRefOid"],
            "is_cross_repository": pr["isCrossRepository"],
            "matched_by": ["mention"],
        }
    ]
    repo.state_path.write_text(json.dumps(legacy_state), encoding="utf-8")
    assert _run_recheck(repo).verdict == "ok"
    resumed = _run_cli(
        repo,
        "survey",
        "--state",
        str(tmp_path / "resumed-state.json"),
        "--resume-state",
        str(repo.state_path),
        "--registry",
        str(repo.registry),
        "--",
        "#42",
    )
    assert resumed.returncode == 0, resumed.stderr
    resumed_state = _parse_ns(resumed.stdout)
    assert resumed_state.route == "initial"
    assert resumed_state.open_prs == []

    result = _run_finish(repo, _base_finish_request(repo, close=True))
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["status"] == "posted" and out["closed"] is True


def test_explicit_refs_and_closing_are_detected_but_contextual_refs_are_not(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
    tmp_path: Path,
) -> None:
    contextual_bodies = [
        "```\nRefs #42\n```",
        "> Refs #42",
        "<!--\nRefs #42\n-->",
        "- Refs #42",
        "- 記法の例:\n\n  Refs #42",
        "説明文\nRefs #42",
        "Refs #42\nは記法の例です。",
        "Refs #42 (docs)",
        "Refs other/repo#42",
        "Refs #420",
    ]
    title = "Studio worktree setup"
    candidates = [
        (21, "feat/issue-41-x", _render_pr_body(tmp_path, title=title, refs_target=True), 41),
        (22, "feat/issue-41-y", "## 関連 Issue\r\nCloses #41\r\nRefs #42\r\n", 41),
        (23, "chore/docs", "実装メモ\n***\nRefs #42", None),
        (24, "chore/upper", f"Refs {WORKSPACE_REPO.upper()}#42", None),
        (25, "chore/closing", "", 42),
        (26, "chore/stacked", "Fixes #42", None),
        (27, "fix/issue-420-x", "", None),
        (28, "chore/comment-syntax", "コメントの開始は `<!--` です。\n\nRefs #42", None),
        (29, "chore/issue-url", f"Refs https://github.com/{WORKSPACE_REPO}/issues/42/", None),
        *((number, f"chore/example-{number}", body, None) for number, body in enumerate(contextual_bodies, 30)),
    ]
    gh_stub(
        {
            "issue": _make_issue(),
            "prs": [
                _make_pr(
                    number,
                    state="OPEN",
                    head_ref=head,
                    head_oid="1" * 40,
                    commits=["1" * 40],
                    title=title,
                    body=body,
                    closing_issues=[_closing_issue(closing)] if closing is not None else None,
                )
                for number, head, body, closing in candidates
            ],
        }
    )

    state = _run_survey(repo, "#42")
    assert state.route == "open_pr"
    assert {pr.number: pr.matched_by for pr in state.open_prs} == {
        21: ["refs"],
        22: ["refs"],
        23: ["refs"],
        24: ["refs"],
        25: ["closing"],
        26: ["refs"],
        28: ["refs"],
        29: ["refs"],
    }


def test_recheck_counts_a_fork_with_the_own_branch_name_but_not_the_own_pr(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
    tmp_path: Path,
) -> None:
    gh_stub({"issue": _make_issue()})
    _run_survey(repo, "#42")
    branch = "fix/issue-42-followup"
    own_sha = _commit_on_new_branch(repo.root, branch, "followup.txt", "followup\n", "followup change")
    own_worktree = tmp_path / "agent-own"
    _git(repo.root, "worktree", "add", "-q", str(own_worktree), branch)
    reg = _run_cli(repo, "register", "--state", str(repo.state_path), "--worktree", str(own_worktree))
    assert reg.returncode == 0, reg.stderr
    gh_stub(
        {
            "issue": _make_issue(),
            "prs": [
                _make_pr(
                    number,
                    state="OPEN",
                    head_ref=branch,
                    head_oid=own_sha,
                    commits=[own_sha],
                    is_cross_repository=is_fork,
                )
                for number, is_fork in [(12, False), (15, True)]
            ],
        }
    )

    out = _run_recheck(repo)
    assert out.verdict == "open_pr"
    assert {pr.number for pr in out.open_prs} == {12, 15}
    assert len(out.reasons) == 1 and "#15" in out.reasons[0]


def test_close_is_refused_when_an_acceptance_criterion_is_unverified(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
    tmp_path: Path,
) -> None:
    _setup_merged_followup(repo, gh_stub)
    result = _run_finish(repo, _base_finish_request(repo, close=True, verified=False))
    assert result.returncode == 2
    assert json.loads(result.stdout)["status"] == "refused"
    assert not _wrote(_read_call_log(tmp_path))


def test_close_is_refused_when_a_refs_only_open_pr_appeared_after_survey(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
    tmp_path: Path,
) -> None:
    fixture, _ = _setup_merged_followup(repo, gh_stub)
    fixture["prs"].append(
        _make_pr(
            11,
            state="OPEN",
            head_ref="chore/docs",
            head_oid="1" * 40,
            commits=["1" * 40],
            title="Docs follow-up",
            body="Refs #42",
        )
    )
    gh_stub(fixture)
    result = _run_finish(repo, _base_finish_request(repo, close=True))
    assert result.returncode == 2
    assert json.loads(result.stdout)["status"] == "refused"
    assert not _wrote(_read_call_log(tmp_path))


def test_record_is_not_posted_when_another_claim_appeared_after_survey(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
    tmp_path: Path,
) -> None:
    _setup_merged_followup(repo, gh_stub)
    origin_main = _git(repo.workspace.origin, "rev-parse", "refs/heads/main")
    _git(repo.workspace.origin, "update-ref", "refs/heads/agent-claims/issue-42", origin_main)
    result = _run_finish(repo, _base_finish_request(repo, close=False))
    assert result.returncode == 2
    assert json.loads(result.stdout)["status"] == "refused"
    assert not _wrote(_read_call_log(tmp_path))


def test_nothing_is_written_when_the_issue_url_differs_from_state(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
    tmp_path: Path,
) -> None:
    fixture, _ = _setup_merged_followup(repo, gh_stub)
    fixture["issue"]["url"] = f"https://github.com/{WORKSPACE_REPO}/pull/42"
    gh_stub(fixture)
    result = _run_finish(repo, _base_finish_request(repo, close=False))
    assert result.returncode == 2
    assert json.loads(result.stdout)["status"] == "refused"
    assert not _wrote(_read_call_log(tmp_path))


def test_close_is_refused_when_own_open_pr_is_not_merged_yet(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
    tmp_path: Path,
) -> None:
    fixture, _ = _setup_merged_followup(repo, gh_stub)
    own_worktree = tmp_path / "agent-own"
    _git(repo.root, "worktree", "add", "-q", "-b", "fix/issue-42-followup", str(own_worktree), "origin/main")
    (own_worktree / "followup.txt").write_text("followup\n", encoding="utf-8")
    _git(own_worktree, "add", "followup.txt")
    _git(own_worktree, "commit", "-qm", "followup change")
    own_sha = _git(own_worktree, "rev-parse", "HEAD")

    reg = _run_cli(repo, "register", "--state", str(repo.state_path), "--worktree", str(own_worktree))
    assert reg.returncode == 0, reg.stderr

    fixture["prs"].append(
        _make_pr(
            12,
            state="OPEN",
            head_ref="fix/issue-42-followup",
            head_oid=own_sha,
            commits=[own_sha],
            title="Follow-up change",
            body="Closes #42",
        )
    )
    gh_stub(fixture)

    result = _run_finish(repo, _base_finish_request(repo, close=True))
    assert result.returncode == 2
    assert json.loads(result.stdout)["status"] == "refused"
    assert not _wrote(_read_call_log(tmp_path))


def test_resumed_survey_finds_own_merged_refs_only_pr_after_cleanup(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
    tmp_path: Path,
) -> None:
    commit_a = _commit_on_new_branch(repo.root, "fix/issue-42-first", "a.txt", "a\n", "commit A")
    fixture: dict[str, Any] = {
        "issue": _make_issue(42),
        "prs": [
            _make_pr(
                7,
                state="MERGED",
                head_ref="fix/issue-42-first",
                head_oid=commit_a,
                commits=[commit_a],
                body="Refs #42",
            )
        ],
        "timeline": [],
        "comments": [],
    }
    gh_stub(fixture)

    initial_state = _run_survey(repo, "#42")
    assert initial_state.route == "followup"

    own_worktree = tmp_path / "agent-own"
    _git(repo.root, "worktree", "add", "-q", "-b", "fix/issue-42-followup", str(own_worktree), "origin/main")
    (own_worktree / "followup.txt").write_text("followup\n", encoding="utf-8")
    _git(own_worktree, "add", "followup.txt")
    _git(own_worktree, "commit", "-qm", "followup change")
    own_sha = _git(own_worktree, "rev-parse", "HEAD")

    reg = _run_cli(repo, "register", "--state", str(repo.state_path), "--worktree", str(own_worktree))
    assert reg.returncode == 0, reg.stderr

    fixture["prs"].append(
        _make_pr(
            12,
            state="MERGED",
            head_ref="fix/issue-42-followup",
            head_oid=own_sha,
            commits=[own_sha],
            body="Refs #42",
        )
    )
    gh_stub(fixture)

    _git(repo.root, "worktree", "remove", "--force", str(own_worktree))
    _git(repo.root, "branch", "-D", "fix/issue-42-first", "fix/issue-42-followup")

    resumed_state_path = tmp_path / "resumed-state.json"
    resumed_result = _run_cli(
        repo,
        "survey",
        "--state",
        str(resumed_state_path),
        "--resume-state",
        str(repo.state_path),
        "--registry",
        str(repo.registry),
        "--",
        "#42",
    )
    assert resumed_result.returncode == 0, resumed_result.stderr
    resumed = _parse_ns(resumed_result.stdout)
    assert resumed.route == "followup"
    assert 12 in [pr.number for pr in resumed.related_prs]


def test_user_specified_open_pr_without_issue_ref_blocks_survey_and_refuses_finish(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
    tmp_path: Path,
) -> None:
    commit_a = _commit_on_new_branch(repo.root, "fix/issue-42-first", "a.txt", "a\n", "commit A")
    _git(repo.root, "branch", "-D", "fix/issue-42-first")

    gh_stub(
        {
            "issue": _make_issue(42, closed_by=[{"number": 7, "url": f"https://github.com/{WORKSPACE_REPO}/pull/7"}]),
            "prs": [
                _make_pr(
                    7,
                    state="MERGED",
                    head_ref="fix/issue-42-first",
                    head_oid=commit_a,
                    commits=[commit_a],
                ),
                _make_pr(
                    11,
                    state="OPEN",
                    head_ref="chore/unrelated",
                    head_oid="1" * 40,
                    commits=["1" * 40],
                    title="Unrelated follow-up",
                    body="No issue reference here.",
                ),
            ],
            "timeline": [],
            "comments": [],
        }
    )

    state = _run_survey(repo, "#42 --pr 11")
    assert state.route == "open_pr"

    result = _run_finish(repo, _base_finish_request(repo, close=True, verified=True))
    assert result.returncode == 2
    assert json.loads(result.stdout)["status"] == "refused"
    assert not _wrote(_read_call_log(tmp_path))


def test_board_child_without_own_claim_refuses_finish_without_writing(
    repo: RepoFixture,
    gh_stub: Callable[[dict[str, Any]], None],
    tmp_path: Path,
) -> None:
    commit_a = _commit_on_new_branch(repo.root, "fix/issue-42-first", "a.txt", "a\n", "commit A")
    _git(repo.root, "branch", "-D", "fix/issue-42-first")

    gh_stub(
        {
            "issue": _make_issue(
                42,
                body="<!-- planning-parallel-issues board:demo child:followup parent:10 -->\nRemaining tasks.",
                closed_by=[{"number": 7, "url": f"https://github.com/{WORKSPACE_REPO}/pull/7"}],
            ),
            "prs": [
                _make_pr(
                    7,
                    state="MERGED",
                    head_ref="fix/issue-42-first",
                    head_oid=commit_a,
                    commits=[commit_a],
                )
            ],
            "timeline": [],
            "comments": [],
        }
    )

    state = _run_survey(repo, "#42")
    assert state.route == "followup"

    result = _run_finish(repo, _base_finish_request(repo, close=True, verified=True))
    assert result.returncode == 2
    assert json.loads(result.stdout)["status"] == "refused"
    assert not _wrote(_read_call_log(tmp_path))
