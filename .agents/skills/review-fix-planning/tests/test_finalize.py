"""PR最終化の順序と未完了判定。GitHubへの書込みはfake ghだけで行う。"""

from __future__ import annotations

import copy
import importlib.util
import json
from collections.abc import Sequence
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import pytest

HELPER = Path(__file__).resolve().parents[1] / "scripts/finalize.py"
SPEC = importlib.util.spec_from_file_location("planning_finalize", HELPER)
assert SPEC is not None and SPEC.loader is not None
mod: Any = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)

REPO = "usaturn/maatlog-poc"
HEAD = "1" * 40
PR = 900


def record() -> dict[str, Any]:
    return {
        "schema": "review-records/v1",
        "pr": {"repository": REPO, "number": PR},
        "round": 1,
        "reviewed_head": HEAD,
        "recorded_at": "2026-10-08T06:00:00Z",
        "planner": {"model": "fixture", "runtime": "pi", "agent_id": "fixture"},
        "seats": [
            {
                "review_file": "fixture",
                "model": "fixture",
                "runtime": "pi",
                "file_head": HEAD[:12],
                "mode": "Initial",
                "rerun": True,
                "merge_recommendation": "Approve",
            }
        ],
        "decisions": [],
        "outcome": "no_fix_needed",
    }


def checks() -> dict[str, Any]:
    return {"head": HEAD, "commands": [{"argv": ["./scripts/ci/verify-devenv.sh"], "exit_code": 0}]}


class FakeGh:
    def __init__(self, *, state: str = "OPEN", repo: str = REPO) -> None:
        self.repo = repo
        self.view: dict[str, Any] = {
            "url": f"https://github.com/{repo}/pull/{PR}",
            "number": PR,
            "headRefOid": HEAD,
            "state": state,
            "isDraft": False,
            "mergeable": "MERGEABLE",
            "mergedAt": "2026-10-08T06:05:00Z" if state == "MERGED" else None,
            "statusCheckRollup": [{"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SUCCESS"}],
            "closingIssuesReferences": [{"number": 901, "url": f"https://github.com/{repo}/issues/901"}],
        }
        self.calls: list[tuple[str, ...]] = []
        self.comments: list[dict[str, Any]] = []
        self.issue_state = "OPEN"
        self.post_fails = False
        self.issue_fails = False
        self.move_after_post = False
        self.merge_stays_open = False
        self.list_fails = False

    def __call__(self, args: Sequence[str], *, input_text: str | None = None) -> CompletedProcess[str]:
        argv = tuple(args)
        self.calls.append(argv)
        value: Any = None
        code = 0
        if argv[1:3] == ("pr", "view"):
            value = self.view
        elif argv[1:4] == ("api", "--paginate", "--slurp"):
            code = 1 if self.list_fails else 0
            value = self.comments
        elif argv[1:3] == ("api", "--method"):
            if self.post_fails:
                code = 1
            else:
                assert input_text is not None
                body = json.loads(input_text)["body"]
                self.comments = [{"id": 99, "body": body, "author_association": "OWNER", "user": {"login": "usaturn"}}]
                value = {"id": 99, "html_url": self.view["url"] + "#issuecomment-99"}
                if self.move_after_post:
                    self.view["headRefOid"] = "2" * 40
        elif argv[1:3] == ("pr", "merge"):
            if not self.merge_stays_open:
                self.view.update(state="MERGED", mergedAt="2026-10-08T06:05:00Z")
            value = {}
        elif argv[1:3] == ("issue", "view"):
            value = {"url": f"https://github.com/{self.repo}/issues/901", "number": 901, "state": self.issue_state}
        elif argv[1:3] == ("issue", "close"):
            if self.issue_fails:
                code = 1
            else:
                self.issue_state = "CLOSED"
            value = {}
        else:
            raise AssertionError(argv)
        return CompletedProcess(list(args), code, json.dumps(copy.deepcopy(value)), "fake failure" if code else "")

    def writes(self) -> list[tuple[str, ...]]:
        return [
            call for call in self.calls if "--method" in call or call[1:3] in (("pr", "merge"), ("issue", "close"))
        ]


@pytest.mark.parametrize("repo", [REPO, "usaturn/maatlog"])
def test_no_fix_result_requires_post_merge_confirmation_and_issue_update(repo: str) -> None:
    gh = FakeGh(repo=repo)
    value = record()
    value["pr"]["repository"] = repo
    result = mod.finalize(value, "## マージ前の状況\n検証済み。追加修正なし。最終化を開始。", checks(), runner=gh)
    assert result["outcome"] == "no_fix_needed" and result["issues"] == [901]
    post, merge, issue = gh.writes()
    assert "POST" in post
    assert merge[merge.index("--match-head-commit") + 1] == HEAD
    # merge commitに固定する。repo-cleanup-after-mergeは祖先関係でマージ済みを判定し、
    # loopの最終化もmerge commitを使う。方式を変えるときはこのテストも合わせて更新する。
    assert "--merge" in merge and not {"--squash", "--rebase"} & set(merge)
    assert not {"--admin", "--auto", "--delete-branch"} & set(merge)
    assert issue[1:3] == ("issue", "close")
    assert gh.calls[-1][1:3] == ("issue", "view")


@pytest.mark.parametrize("mutation", ["head", "missing", "failed", "bool"])
def test_missing_or_wrong_verification_stops_before_network(mutation: str) -> None:
    evidence = checks()
    if mutation == "head":
        evidence["head"] = "2" * 40
    elif mutation == "missing":
        evidence["commands"] = []
    else:
        evidence["commands"][0]["exit_code"] = True if mutation == "bool" else 1
    gh = FakeGh()
    result = mod.finalize(record(), "状況", evidence, runner=gh)
    assert result["outcome"] == "stopped" and gh.calls == []


@pytest.mark.parametrize("condition", ["draft", "moving", "mergeable", "state"])
def test_invalid_pr_state_does_not_post_or_merge(condition: str) -> None:
    gh = FakeGh()
    key, value = {
        "draft": ("isDraft", True),
        "moving": ("headRefOid", "2" * 40),
        "mergeable": ("mergeable", "UNKNOWN"),
        "state": ("state", "CLOSED"),
    }[condition]
    gh.view[key] = value
    assert mod.finalize(record(), "状況", checks(), runner=gh)["outcome"] == "stopped"
    assert gh.writes() == []


@pytest.mark.parametrize(
    "rollup",
    [
        [],
        [{"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "FAILURE"}],
        [{"__typename": "CheckRun", "status": "IN_PROGRESS", "conclusion": None}],
    ],
)
def test_public_repository_ci_must_be_green(rollup: list[Any]) -> None:
    gh = FakeGh(repo="usaturn/maatlog")
    gh.view["statusCheckRollup"] = rollup
    value = record()
    value["pr"]["repository"] = gh.repo
    assert mod.finalize(value, "状況", checks(), runner=gh)["outcome"] == "stopped"
    assert gh.writes() == []


def test_parent_ci_is_not_required_but_actual_verification_is() -> None:
    gh = FakeGh()
    gh.view["statusCheckRollup"] = []
    assert mod.finalize(record(), "状況", checks(), runner=gh)["outcome"] == "no_fix_needed"


def test_comment_rejection_cannot_be_bypassed_with_manual_post() -> None:
    gh = FakeGh()
    gh.post_fails = True
    result = mod.finalize(record(), "状況", checks(), runner=gh)
    assert result["outcome"] == "stopped"
    assert len(gh.writes()) == 1


def test_moving_head_after_post_is_not_merged() -> None:
    gh = FakeGh()
    gh.move_after_post = True
    assert mod.finalize(record(), "状況", checks(), runner=gh)["outcome"] == "stopped"
    assert len(gh.writes()) == 1 and "POST" in gh.writes()[0]


def test_merge_command_success_without_merged_state_is_not_completion() -> None:
    gh = FakeGh()
    gh.merge_stays_open = True
    assert mod.finalize(record(), "状況", checks(), runner=gh)["outcome"] == "stopped"
    assert all(call[1:3] != ("issue", "close") for call in gh.calls)


def test_already_merged_same_head_only_resumes_issue_updates() -> None:
    gh = FakeGh(state="MERGED")
    assert mod.finalize(record(), "状況", checks(), runner=gh)["outcome"] == "no_fix_needed"
    assert gh.writes() == [("gh", "issue", "close", "901", "--repo", REPO)]


def test_issue_update_failure_is_reported_after_real_merge() -> None:
    gh = FakeGh()
    gh.issue_fails = True
    result = mod.finalize(record(), "状況", checks(), runner=gh)
    assert result["outcome"] == "stopped" and result["merged"] is True
    assert "external:" in result["stop_reason"]


@pytest.mark.parametrize("bad_planner", [None, [], "invalid"])
def test_malformed_record_is_stopped_before_network(bad_planner: Any) -> None:
    value = record()
    value["planner"] = bad_planner
    gh = FakeGh()
    result = mod.finalize(value, "状況", checks(), runner=gh)
    assert result["outcome"] == "stopped" and gh.calls == []


def cli_args(tmp_path: Path, result: Path) -> list[str]:
    record_file = tmp_path / "record.json"
    record_file.write_text(json.dumps(record()))
    body_file = tmp_path / "body.md"
    body_file.write_text("マージ前の状況")
    checks_file = tmp_path / "checks.json"
    checks_file.write_text(json.dumps(checks()))
    return [
        "--record-file",
        str(record_file),
        "--body-file",
        str(body_file),
        "--checks-file",
        str(checks_file),
        "--result-file",
        str(result),
    ]


@pytest.mark.parametrize("bad", ["missing", "directory", "symlink"])
def test_unusable_result_path_stops_before_gh(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    bad: str,
) -> None:
    result = tmp_path / "result.json"
    target = tmp_path / "other-session.json"
    if bad == "missing":
        result = tmp_path / "missing" / "result.json"
    elif bad == "directory":
        result.mkdir()
    else:
        target.write_text("preserve")
        result.symlink_to(target)
    gh = FakeGh()
    monkeypatch.setattr(mod.poster, "GhRunner", lambda: gh)
    assert mod.main(cli_args(tmp_path, result)) == 2
    assert gh.calls == []
    if bad == "symlink":
        assert target.read_text() == "preserve"


def test_cli_saves_and_reports_actual_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = tmp_path / "result.json"
    result.write_text("prior result")
    gh = FakeGh()
    monkeypatch.setattr(mod.poster, "GhRunner", lambda: gh)
    assert mod.main(cli_args(tmp_path, result)) == 0
    actual = json.loads(capsys.readouterr().out)
    assert json.loads(result.read_text()) == actual
    assert actual["merged"] is True and actual["issues"] == [901]


def test_post_operation_save_failure_preserves_observed_effects_in_stdout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = tmp_path / "result.json"
    result.write_text("prior result")
    gh = FakeGh()
    monkeypatch.setattr(mod.poster, "GhRunner", lambda: gh)

    def failed_replace(source: Any, destination: Any) -> None:
        raise OSError("simulated result persistence failure")

    monkeypatch.setattr("os.replace", failed_replace)
    assert mod.main(cli_args(tmp_path, result)) == 2
    actual = json.loads(capsys.readouterr().out)
    assert actual["outcome"] == "stopped" and actual["merged"] is True and actual["issues"] == [901]
    assert actual["stop_reason"].startswith("environment:")
    assert result.read_text() == "prior result"


def test_known_manual_merge_is_not_lost_on_later_read_failure() -> None:
    gh = FakeGh(state="MERGED")
    gh.list_fails = True
    actual = mod.finalize(record(), "状況", checks(), runner=gh)
    assert actual["outcome"] == "stopped" and actual["merged"] is True
    assert gh.writes() == []


def test_foreign_or_malformed_closing_issue_is_never_closed() -> None:
    gh = FakeGh()
    gh.view["closingIssuesReferences"] = [{"number": 901, "url": "https://github.com/other/repo/issues/901"}]
    result = mod.finalize(record(), "状況", checks(), runner=gh)
    assert result["outcome"] == "stopped"
    assert all(call[1:3] != ("issue", "close") for call in gh.calls)
