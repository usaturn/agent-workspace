from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from tools.agent_runner import hooks
from tools.agent_runner.agy_identity import observe_agy_identity
from tools.agent_runner.models import (
    Agent,
    Assignment,
    Attempt,
    BatchResult,
    Config,
    Identity,
    Request,
    Result,
    Role,
    Workflow,
)
from tools.agent_runner.runner import run_workflow
from tools.test_support.agy import write_agy_cli

SCRIPT = Path(__file__).parents[1] / "scripts" / "review_run.py"
SPEC = importlib.util.spec_from_file_location("review_run", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
review_run = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review_run)
IDENTITY_SPEC = importlib.util.spec_from_file_location("review_identity", SCRIPT.with_name("review_identity.py"))
assert IDENTITY_SPEC is not None and IDENTITY_SPEC.loader is not None
review_identity = importlib.util.module_from_spec(IDENTITY_SPEC)
IDENTITY_SPEC.loader.exec_module(review_identity)
REPOSITORY = "example/syncer"

pytest_plugins = ("tools.test_support.plugin",)
pytestmark = pytest.mark.usefixtures("outside_runner")


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def prepared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> dict[str, Any]:
    pr_number = getattr(request, "param", 7)
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    parent, source, remote, caller = (tmp_path / name for name in ("parent", "source", "remote.git", "caller"))
    for checkout in (parent, source):
        subprocess.run(["git", "init", "-b", "main", str(checkout)], check=True, capture_output=True)
        git(checkout, "config", "user.name", "Test")
        git(checkout, "config", "user.email", "test@example.com")
        (checkout / ".gitignore").write_text("/reviews/\n", encoding="utf-8")
        git(checkout, "add", ".gitignore")
        git(checkout, "commit", "-m", "base")
    git(parent, "remote", "add", "origin", "https://github.com/usaturn/maatlog-poc.git")
    git(source, "switch", "-c", "feature")
    (source / "README.md").write_text("a harmless fixture\n", encoding="utf-8")
    git(source, "add", "README.md")
    git(source, "commit", "-m", "PR change")
    head = git(source, "rev-parse", "HEAD")
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    git(source, "push", str(remote), "main", "feature", f"feature:refs/pull/{pr_number}/head")
    git(source, "remote", "add", "origin", f"https://github.com/{REPOSITORY}.git")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{remote.as_uri()}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", f"https://github.com/{REPOSITORY}.git")
    target = review_run.workspace.load_review_target()

    def live_pr(repository: str, number: int, *, runner: Any = None) -> Any:
        assert (repository, number) == (REPOSITORY, pr_number)
        return target.PullRequest(
            repository,
            number,
            f"https://github.com/{repository}/pull/{number}",
            "feature",
            head,
            repository,
            "main",
            "open",
            f"https://github.com/{repository}.git",
        )

    def parent_root() -> Path:
        return parent

    monkeypatch.setattr(target, "fetch_pull_request", live_pr)
    monkeypatch.setattr(target, "default_parent_root", parent_root)
    caller.mkdir()
    monkeypatch.chdir(caller)
    runner_request = Request(
        run_id="run-568",
        request_id="request-7",
        agent_id="fixture-reviewer",
        role="inspect",
        work_dir=caller,
        prompt="review",
        deadline_seconds=600.0,
        result_shape="json",
    )
    request_path = tmp_path / "request.json"
    request_path.write_text(runner_request.model_dump_json(), encoding="utf-8")
    comments = tmp_path / "comments.json"
    comments.write_text("[]", encoding="utf-8")
    argv = [
        "prepare",
        "--pr",
        f"https://github.com/{REPOSITORY}/pull/{pr_number}",
        "--runtime",
        "claude-code",
        "--model-name",
        "observed-model",
        "--request",
        str(request_path),
        "--source-root",
        str(source),
        "--records-comments",
        str(comments),
        "--temp-root",
        str(tmp_path / "sessions"),
    ]
    args = review_run.parser().parse_args(argv)
    return {
        "args": args,
        "argv": argv,
        "parent": parent,
        "source": source,
        "remote": remote,
        "head": head,
        "request_path": request_path,
        "comments": comments,
        "caller": caller,
    }


def mark_reviewed(result: dict[str, Any]) -> None:
    draft = Path(result["draft"])
    draft.write_text(
        f"- 対象: PR #7 / head {result['reviewed_head'][:12]} / 2026-10-08\n"
        "- レビュアー: observed-model（ランタイム: claude-code）\n\n"
        "## Review history\n\n| Reviewed at (UTC) | HEAD | Mode |\n|---|---|---|\n"
        f"| 2026-10-08T00:00:00Z | `{result['reviewed_head'][:12]}` | Initial |\n\n"
        "## Summary\n\n全体差分を確認。activeな指摘なし。\n",
        encoding="utf-8",
    )
    findings = Path(result["findings_draft"])
    document = json.loads(findings.read_text(encoding="utf-8"))
    document["coverage"]["read"] = ["PR全体差分とREADME.md全文"]
    findings.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


def test_prepare_binds_request_and_local_records(prepared: dict[str, Any]) -> None:
    result = review_run.prepare(prepared["args"])
    assert result["status"] == "prepared"
    assert (result["run_id"], result["request_id"], result["agent_id"], result["role"]) == (
        "run-568",
        "request-7",
        "fixture-reviewer",
        "inspect",
    )
    assert result["pr_head"] == result["reviewed_head"] == prepared["head"]
    assert result["records"]["decisions"] == []
    assert result["base"] == git(prepared["source"], "rev-parse", "main")
    assert result["diff_command"][-1] == f"{result['base']}..{prepared['head']}"


def pinned_tool_startup(prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """runner の linked worktree を起動 checkout にし、親 main checkout が動く一時 repo を作る。"""
    tool = tmp_path / "tool-repo"
    subprocess.run(["git", "init", "-b", "main", str(tool)], check=True, capture_output=True)
    git(tool, "config", "user.name", "Test")
    git(tool, "config", "user.email", "test@example.com")
    skill = tool / review_run.SKILL_PATH
    skill.parent.mkdir(parents=True)
    skill.write_text("pinned review skill\n", encoding="utf-8")
    reference = skill.parent / "references" / "noninteractive.md"
    reference.parent.mkdir()
    reference.write_text("pinned reference\n", encoding="utf-8")
    git(tool, "add", ".")
    git(tool, "commit", "-m", "pinned tools")
    commit = git(tool, "rev-parse", "HEAD")
    runner = tmp_path / "runner worktree"
    git(tool, "worktree", "add", "--detach", str(runner), commit)
    skill.write_text("parent moved on\n", encoding="utf-8")
    git(tool, "add", ".")
    git(tool, "commit", "-m", "parent moves on")
    request = Request(
        run_id="run-568",
        request_id="request-7",
        agent_id="fixture-reviewer",
        role="inspect",
        work_dir=runner,
        prompt="review",
        deadline_seconds=600.0,
        result_shape="json",
    )
    request_path = tmp_path / "pinned-request.json"
    request_path.write_text(request.model_dump_json(), encoding="utf-8")
    argv = list(prepared["argv"])
    argv[argv.index("--request") + 1] = str(request_path)
    argv.extend(["--tool-commit", commit])
    monkeypatch.setattr(review_run, "ROOT", runner)
    monkeypatch.chdir(runner)
    return {
        "args": review_run.parser().parse_args(argv),
        "tool": tool,
        "runner": runner,
        "commit": commit,
        "reference": reference.relative_to(tool).as_posix(),
        "request": str(request_path),
    }


def blob_content(root: Path, revision: str, path: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(root), "cat-file", "blob", f"{revision}:{path}"], check=True, capture_output=True
    ).stdout


def blob_digest(root: Path, revision: str, path: str) -> str:
    return hashlib.sha256(blob_content(root, revision, path)).hexdigest()


def test_pinned_prepare_and_complete_keep_the_startup_checkout_version(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    startup = pinned_tool_startup(prepared, tmp_path, monkeypatch)
    result = review_run.prepare(startup["args"])
    assert result["status"] == "prepared"
    tools = {"commit": startup["commit"], "worktree": str(startup["runner"])}
    assert result["review_tools"] == tools
    state = json.loads(Path(result["state_file"]).read_text(encoding="utf-8"))
    assert state["run_context"]["review_tools"] == tools
    # レビュー中に親 main checkout が次の commit へ切り替わる
    (startup["tool"] / "moved.txt").write_text("parent moved during review\n", encoding="utf-8")
    git(startup["tool"], "add", "moved.txt")
    git(startup["tool"], "commit", "-m", "parent moved during review")
    moved = git(startup["tool"], "rev-parse", "HEAD")
    assert moved != startup["commit"]
    # 未追跡のキャッシュ・ログは固定版の追跡差分に含めない
    (startup["runner"] / "review-cache.log").write_text("scratch\n", encoding="utf-8")
    mark_reviewed(result)
    completed = review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert completed["status"] == "success"
    document = json.loads(Path(completed["findings_file"]).read_text(encoding="utf-8"))
    saved_skill = document["reviewer"]["provenance"]["skills"][0]
    assert saved_skill["sha256"] == hashlib.sha256((startup["runner"] / saved_skill["path"]).read_bytes()).hexdigest()
    assert saved_skill["sha256"] == blob_digest(startup["runner"], startup["commit"], saved_skill["path"])
    assert saved_skill["sha256"] != blob_digest(startup["tool"], moved, saved_skill["path"])
    assert completed["review_tools"] == result["review_tools"] == tools


def test_pinned_review_refuses_a_changed_tracked_tool_file_before_saving(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    startup = pinned_tool_startup(prepared, tmp_path, monkeypatch)
    result = review_run.prepare(startup["args"])
    assert result["status"] == "prepared"
    mark_reviewed(result)
    reference = startup["runner"] / startup["reference"]
    reference.write_text("changed while the review was running\n", encoding="utf-8")
    assert review_run.main(["complete", "--state", result["state_file"]]) != 0
    failed = json.loads(capsys.readouterr().out)
    assert failed["status"] == "failed"
    assert failed["reason_code"] == "review_tool_changed"
    assert failed["review_file"] is None and failed["findings_file"] is None
    assert not (prepared["parent"] / result["destination"]).exists()
    assert Path(result["state_file"]).exists()
    # index だけが commit と違い、作業ツリーが commit と同じ状態も拒否する
    git(startup["runner"], "add", startup["reference"])
    reference.write_bytes(blob_content(startup["runner"], startup["commit"], startup["reference"]))
    # 固定付き state の fail も、実行記録を更新する前に同じ版を再検査する
    before = Path(result["run_record"]).read_bytes()
    assert review_run.main(["fail", "--state", result["state_file"], "--reason", "review interrupted"]) != 0
    stopped = json.loads(capsys.readouterr().out)
    assert stopped["reason_code"] == "review_tool_changed"
    assert Path(result["run_record"]).read_bytes() == before
    # state を作る前の fail も、依頼された版の不一致を同じ分類で返し、記録を作らない
    assert (
        review_run.main(
            [
                "fail",
                "--request",
                startup["request"],
                "--tool-commit",
                startup["commit"],
                "--reason",
                "review interrupted before prepare",
            ]
        )
        != 0
    )
    unprepared = json.loads(capsys.readouterr().out)
    assert unprepared["reason_code"] == "review_tool_changed"
    assert len(run_records(prepared["parent"])) == 1


def test_verify_review_tools_keeps_the_index_and_sees_tracked_changes(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    startup = pinned_tool_startup(prepared, tmp_path, monkeypatch)
    runner = startup["runner"]
    index = (runner / git(runner, "rev-parse", "--git-path", "index")).resolve()
    # 内容は同じで stat だけ古い追跡ファイルを置き、Git の index 更新を誘う
    os.utime(runner / startup["reference"], (1_000_000_000, 1_000_000_000))
    before = index.read_bytes()
    review_run.verify_review_tools(runner, startup["commit"])
    assert index.read_bytes() == before
    (runner / startup["reference"]).write_text("changed by another process\n", encoding="utf-8")
    with pytest.raises(review_run.Rejected) as refusal:
        review_run.verify_review_tools(runner, startup["commit"])
    assert refusal.value.reason_code == "review_tool_changed"


def test_verify_review_tools_sees_a_staged_gitlink(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    startup = pinned_tool_startup(prepared, tmp_path, monkeypatch)
    runner = startup["runner"]
    embedded = runner / "embedded"
    subprocess.run(["git", "init", "-b", "main", str(embedded)], check=True, capture_output=True)
    (embedded / "cache.txt").write_text("nested repository\n", encoding="utf-8")
    git(embedded, "add", "cache.txt")
    git(embedded, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "nested")
    # レビュー中に埋め込みリポジトリを誤って stage しても、index は固定した HEAD と違う
    git(runner, "add", "embedded")
    with pytest.raises(review_run.Rejected) as refusal:
        review_run.verify_review_tools(runner, startup["commit"])
    assert refusal.value.reason_code == "review_tool_changed"


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read directories regardless of their permissions")
def test_verify_review_tools_rejects_a_tracked_path_it_cannot_inspect(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    startup = pinned_tool_startup(prepared, tmp_path, monkeypatch)
    runner = startup["runner"]
    references = (runner / startup["reference"]).parent
    # git status は追跡パスの lstat に失敗しても stderr へ出すだけで 0 で終わる
    references.chmod(0)
    try:
        with pytest.raises(review_run.Rejected) as refusal:
            review_run.verify_review_tools(runner, startup["commit"])
        assert refusal.value.reason_code == "review_tool_changed"
    finally:
        references.chmod(0o700)


def test_missing_skill_during_a_single_review_is_a_review_tool_change(
    prepared: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    result = review_run.prepare(prepared["args"])
    assert result["status"] == "prepared"
    mark_reviewed(result)
    # レビュー中に SKILL.md が削除・移動され、成果の保存時には読めない
    monkeypatch.setattr(review_run, "SKILL_PATH", ".agents/skills/pr-review/missing-skill.md")
    assert review_run.main(["complete", "--state", result["state_file"]]) != 0
    failed = json.loads(capsys.readouterr().out)
    assert failed["status"] == "failed"
    assert failed["reason_code"] == "review_tool_changed"
    assert failed["review_file"] is None and failed["findings_file"] is None


def configure_base_fetch(prepared: dict[str, Any], tmp_path: Path) -> tuple[Path, str, str]:
    """base が diverged（利用者の追跡 ref が PR の head）で、未 push の commit をレビューする状態を作る。"""
    source, remote = prepared["source"], prepared["remote"]
    base = git(source, "rev-parse", "main")
    git(source, "switch", "-c", "remote-base", "main")
    (source / "base.txt").write_text("remote base advanced\n", encoding="utf-8")
    git(source, "add", "base.txt")
    git(source, "commit", "-m", "advance remote base")
    git(source, "push", str(remote), "HEAD:main")
    git(source, "tag", "remote-base-only")
    git(source, "push", str(remote), "refs/tags/remote-base-only")
    git(source, "tag", "-d", "remote-base-only")
    git(source, "switch", "feature")
    remote_base = git(remote, "rev-parse", "refs/heads/main")
    git(source, "update-ref", "refs/remotes/origin/main", prepared["head"])
    (source / "local.txt").write_text("not pushed\n", encoding="utf-8")
    git(source, "add", "local.txt")
    git(source, "commit", "-m", "local review target")
    prepared["args"].review_commit = git(source, "rev-parse", "HEAD")
    sibling = tmp_path / "sibling worktree"
    git(source, "worktree", "add", "--detach", str(sibling), prepared["head"])
    git(source, "update-ref", "refs/worktree/pr-review-base", prepared["head"])
    git(sibling, "update-ref", "refs/worktree/pr-review-base", prepared["head"])
    # PR の head の fetch（fetch_pull_head）が refmap・FETCH_HEAD を守ることも確かめる
    git(source, "config", "--add", "remote.origin.fetch", "+refs/pull/*/head:refs/remotes/origin/pr-*")
    (source / ".git" / "FETCH_HEAD").write_text("preserve caller fetch result\n", encoding="utf-8")
    return sibling, base, remote_base


def shared_refs(root: Path) -> str:
    return git(root, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/remotes", "refs/tags")


def test_prepare_preserves_shared_refs_and_other_worktree_base_refs(prepared: dict[str, Any], tmp_path: Path) -> None:
    sibling, base, remote_base = configure_base_fetch(prepared, tmp_path)
    source = prepared["source"]
    before = shared_refs(source)
    snapshot = review_run.workspace.snapshot(source)
    result = review_run.prepare(prepared["args"])
    assert result["status"] == "prepared"
    assert shared_refs(source) == shared_refs(sibling) == before
    assert review_run.workspace.snapshot(source) == snapshot
    assert result["base"] == base
    assert git(Path(result["worktree"]), "rev-parse", "refs/worktree/pr-review-base") == remote_base
    for checkout in (source, sibling):
        assert git(checkout, "rev-parse", "refs/worktree/pr-review-base") == prepared["head"]
    assert set(
        git(Path(result["worktree"]), "diff", "--name-only", f"{base}..{result['reviewed_head']}").splitlines()
    ) == {"README.md", "local.txt"}
    mark_reviewed(result)
    completed = review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert completed["status"] == "success" and completed["cleanup"] == "success"
    assert shared_refs(source) == shared_refs(sibling) == before
    assert (source / ".git" / "FETCH_HEAD").read_text(encoding="utf-8") == "preserve caller fetch result\n"
    assert not Path(result["state_file"]).parent.exists()


def test_prepare_returns_skip_decisions_through_ordinary_comments(prepared: dict[str, Any], tmp_path: Path) -> None:
    builder = review_run.workspace._load_script(
        "fixture_builder",
        SCRIPT.parents[1] / "evals/build_fixture.py",
    )
    built = builder.build("update-decided", tmp_path / "fixture")
    prepared["comments"].write_bytes(Path(built["pr_comments"]).read_bytes())
    result = review_run.prepare(prepared["args"])
    assert {item["state"] for item in result["records"]["decisions"]} == {"fix", "skip"}


def test_complete_saves_zero_findings_with_provenance(prepared: dict[str, Any]) -> None:
    result = review_run.prepare(prepared["args"])
    mark_reviewed(result)
    completed = review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert completed["status"] == "success"
    assert completed["active_findings"] == 0
    assert completed["request_id"] == "request-7"
    assert completed["cleanup"] == "success"
    document = json.loads(Path(completed["findings_file"]).read_text(encoding="utf-8"))
    assert document["reviewer"]["provenance"]["agent_id"] == "fixture-reviewer"
    assert document["reviewer"]["provenance"]["run_id"] == "run-568"
    assert document["timing"]["seconds"] > 0
    markdown = Path(completed["review_file"]).read_text(encoding="utf-8")
    execution = json.loads(markdown.split("<!-- pr-review:execution -->\n```json\n", 1)[1].split("\n```", 1)[0])
    assert execution["timing"] == document["timing"]
    assert execution["reviewer"] == document["reviewer"]
    assert not Path(result["state_file"]).parent.exists()


def test_fail_does_not_end_the_review_of_another_attempt(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = review_run.prepare(prepared["args"])
    run_record = Path(result["run_record"])
    before = run_record.read_bytes()
    request = Request.model_validate_json(prepared["request_path"].read_bytes())
    other_request = tmp_path / "other-request.json"
    other_request.write_text(request.model_copy(update={"request_id": "another-attempt"}).model_dump_json(), "utf-8")
    argv = ["fail", "--state", result["state_file"], "--request", str(other_request), "--reason", "review abandoned"]

    assert review_run.main(argv) != 0
    assert run_record.read_bytes() == before
    refusal = json.loads(capsys.readouterr().out)
    assert refusal["rejection"]["next_operations"][0]["operation"] == "fail"


@pytest.mark.parametrize("failure", ["binding", "reviewer", "coverage", "head", "api"])
def test_complete_preserves_failure_as_failed_result(
    prepared: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    result = review_run.prepare(prepared["args"])
    mark_reviewed(result)
    if failure == "binding":
        request = json.loads(prepared["request_path"].read_text(encoding="utf-8"))
        request["request_id"] = "another-request"
        prepared["request_path"].write_text(json.dumps(request), encoding="utf-8")
    elif failure in {"reviewer", "coverage"}:
        findings = Path(result["findings_draft"])
        document = json.loads(findings.read_text(encoding="utf-8"))
        if failure == "reviewer":
            document["reviewer"]["provenance"]["agent_id"] = "another-agent"
        else:
            document["coverage"]["read"] = []
        findings.write_text(json.dumps(document), encoding="utf-8")
    else:

        def moved(_repository: str, _number: int) -> str:
            if failure == "api":
                raise review_run.workspace.WorkspaceError("API unavailable")
            return "f" * 40

        monkeypatch.setattr(review_run.workspace, "current_pr_head", moved)
    assert review_run.main(["complete", "--state", result["state_file"]]) != 0
    failed = json.loads(capsys.readouterr().out)
    assert failed["status"] == "failed"
    assert failed["request_id"] == "request-7"
    assert failed["active_findings"] is None
    assert failed["reason"]
    assert failed["retained_paths"]["worktree"] == result["worktree"]
    assert failed["retained_paths"]["draft"] == result["draft"]
    state = json.loads(Path(result["state_file"]).read_text(encoding="utf-8"))
    destination = prepared["parent"] / state["destination"]
    assert not destination.exists()
    assert not (destination.parent / "findings" / f"{destination.stem}-{state['commit'][:12]}.json").exists()


def test_recalled_complete_of_a_stale_session_keeps_the_newer_saved_review(
    prepared: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stale = review_run.prepare(prepared["args"])
    mark_reviewed(stale)
    findings = Path(stale["findings_draft"])
    valid = json.loads(findings.read_text(encoding="utf-8"))
    findings.write_text(json.dumps({**valid, "coverage": {**valid["coverage"], "read": []}}), encoding="utf-8")
    argv = ["complete", "--state", stale["state_file"]]
    assert review_run.main(argv) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"

    source, remote = prepared["source"], prepared["remote"]
    (source / "README.md").write_text("new content in the PR\n", encoding="utf-8")
    git(source, "add", "README.md")
    git(source, "commit", "-m", "advance PR head")
    head = git(source, "rev-parse", "HEAD")
    git(source, "push", str(remote), "feature", "feature:refs/pull/7/head")
    target = review_run.workspace.load_review_target()
    fetch = target.fetch_pull_request

    def live_pr(repository: str, number: int, *, runner: Any = None) -> Any:
        return fetch(repository, number, runner=runner)._replace(head_sha=head)

    monkeypatch.setattr(target, "fetch_pull_request", live_pr)
    newer = review_run.prepare(prepared["args"])
    mark_reviewed(newer)
    saved = review_run.complete(argparse.Namespace(state=newer["state_file"]))
    assert saved["status"] == "success"
    review = Path(saved["review_file"])
    candidates = Path(saved["findings_file"])
    review_bytes, findings_bytes = review.read_bytes(), candidates.read_bytes()

    findings.write_text(json.dumps(valid, ensure_ascii=False), encoding="utf-8")
    assert review_run.main(argv) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"
    assert review.read_bytes() == review_bytes
    assert candidates.read_bytes() == findings_bytes
    assert not (candidates.parent / f"{review.stem}-{stale['reviewed_head'][:12]}.json").exists()


def test_prepare_rejects_wrong_request_workdir_and_shape(prepared: dict[str, Any]) -> None:
    value = json.loads(prepared["request_path"].read_text(encoding="utf-8"))
    value["work_dir"] = str(prepared["source"])
    prepared["request_path"].write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(review_run.Rejected) as refusal:
        review_run.prepare(prepared["args"])
    assert refusal.value.action == "fix_invocation"


def agy_attempt(root: Path, name: str, *, model: str, session: str) -> Path:
    """runner の attempt と同じ配置で request.json/worktree/stdout.log を置く。"""
    attempt = root / "artifacts" / name / "attempt-1"
    worktree = attempt / "worktree"
    worktree.mkdir(parents=True)
    request = Request(
        run_id="run-568",
        request_id=f"request-{name}",
        agent_id="fixture-reviewer",
        role="inspect",
        work_dir=worktree,
        prompt="review",
        deadline_seconds=600.0,
        result_shape="json",
    )
    (attempt / "request.json").write_text(request.model_dump_json(), encoding="utf-8")
    init = {"event": "init", "conversation_id": session, "init": {"model": model}}
    # 先頭 init は完結。後続行は並行書き込み中で、途中の JSON のまま切れている。
    (attempt / "stdout.log").write_text(json.dumps(init, ensure_ascii=False) + "\n" + '{"event":', encoding="utf-8")
    return attempt


def test_prepare_agy_observes_only_the_current_attempt(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 別 attempt の観測の取り込みや後続の不完全行での失敗は、誤った reviewer を黙って保存する。
    identities = [(f"agy-model-{uuid.uuid4().hex}", f"conversation-{uuid.uuid4().hex}") for _ in range(2)]
    attempts = [
        agy_attempt(tmp_path, name, model=model, session=session)
        for name, (model, session) in zip(("a", "b"), identities, strict=True)
    ]
    args = prepared["args"]
    args.runtime = "agy"
    for index, (attempt, (model, session)) in enumerate(zip(attempts, identities, strict=True)):
        monkeypatch.chdir(attempt / "worktree")
        args.request = str(attempt / "request.json")
        # 1 回目は省略を通常の呼び方にし、2 回目は観測値と同じ指定だけを通す。
        args.model_name = model if index else None
        result = review_run.prepare(args)
        assert result["status"] == "prepared"
        assert result["reviewer"]["model"] == model
        assert result["reviewer"]["provenance"]["session_id"] == session
        mark_reviewed(result)
        completed = review_run.complete(argparse.Namespace(state=result["state_file"]))
        assert completed["status"] == "success"
        document = json.loads(Path(completed["findings_file"]).read_text(encoding="utf-8"))
        assert document["reviewer"]["model"] == model
        assert document["reviewer"]["provenance"]["session_id"] == session
    # 同じ cwd から別 attempt の request を渡したら、記録もセッションも作らない。
    records_before = run_records(prepared["parent"])
    sessions_before = sorted((tmp_path / "sessions").iterdir())
    args.request = str(attempts[0] / "request.json")
    args.model_name = None
    with pytest.raises(review_run.Rejected):
        review_run.prepare(args)
    assert run_records(prepared["parent"]) == records_before
    assert sorted((tmp_path / "sessions").iterdir()) == sessions_before


def test_prepare_nonrunner_marks_unobserved_identity_unknown(prepared: dict[str, Any]) -> None:
    prepared["args"].request = None
    result = review_run.prepare(prepared["args"])
    document = json.loads(Path(result["findings_draft"]).read_text(encoding="utf-8"))
    provenance = document["reviewer"]["provenance"]
    unobserved = {
        result["run_id"],
        result["request_id"],
        result["agent_id"],
        result["role"],
        provenance["provider"],
        provenance["effort"],
        provenance["cli_version"],
    }
    assert len(unobserved) == 1


def test_rereview_inherits_only_its_own_agents_previous_review(prepared: dict[str, Any], tmp_path: Path) -> None:
    a_result = review_run.prepare(review_run.parser().parse_args(prepared["argv"]))
    mark_reviewed(a_result)
    a_completed = review_run.complete(argparse.Namespace(state=a_result["state_file"]))
    assert a_completed["status"] == "success"
    a_saved_bytes = Path(a_completed["review_file"]).read_bytes()

    b_request = json.loads(prepared["request_path"].read_text(encoding="utf-8"))
    b_request["request_id"] = "request-8"
    b_request["agent_id"] = "second-reviewer"
    b_request_path = tmp_path / "request-b.json"
    b_request_path.write_text(json.dumps(b_request), encoding="utf-8")
    b_argv = list(prepared["argv"])
    b_argv[b_argv.index("--request") + 1] = str(b_request_path)
    b_result = review_run.prepare(review_run.parser().parse_args(b_argv))
    assert b_result["previous_review"] is None
    assert b_result["destination"] != a_result["destination"]

    a2_result = review_run.prepare(review_run.parser().parse_args(prepared["argv"]))
    assert a2_result["previous_review"] is not None
    assert Path(a2_result["previous_review"]).read_bytes() == a_saved_bytes


def test_new_session_rejects_the_reserved_separator_in_the_model_name(prepared: dict[str, Any]) -> None:
    argv = list(prepared["argv"])
    argv[argv.index("--model-name") + 1] = "observed--model"
    with pytest.raises(review_run.Rejected):
        review_run.prepare(review_run.parser().parse_args(argv))
    assert not (prepared["parent"] / "reviews").exists()


def test_complete_keeps_the_saved_review_successful_when_cleanup_fails(
    prepared: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = review_run.prepare(prepared["args"])
    mark_reviewed(result)

    def cleanup_failure(_args: argparse.Namespace) -> None:
        raise review_run.workspace.WorkspaceError("cleanup refused")

    monkeypatch.setattr(review_run.workspace, "cleanup", cleanup_failure)
    completed = review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert completed["status"] == "success"
    assert completed["cleanup"] == "failed"
    assert completed["retained_paths"]["worktree"] == result["worktree"]
    assert Path(completed["review_file"]).is_file()
    assert Path(completed["findings_file"]).is_file()
    assert Path(result["state_file"]).exists()
    assert only_record(prepared["parent"])["status"] == "success"


# --- 実行記録（Issue #601） ---------------------------------------------------------------------------------------


def run_records(parent: Path) -> list[Path]:
    return sorted((parent / "reviews").glob("*/*/#*/runs/*.json"))


def only_record(parent: Path) -> dict[str, Any]:
    paths = run_records(parent)
    assert len(paths) == 1, paths
    return review_run.record.findings.validate_document(json.loads(paths[0].read_text(encoding="utf-8")))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_success_record_matches_saved_outputs_and_candidates(prepared: dict[str, Any]) -> None:
    result = review_run.prepare(prepared["args"])
    assert Path(result["run_record"]) == run_records(prepared["parent"])[0]
    assert only_record(prepared["parent"])["status"] == "started"
    mark_reviewed(result)
    completed = review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert completed["status"] == "success" and completed["run_record"] == result["run_record"]
    record = only_record(prepared["parent"])
    candidates = json.loads(Path(completed["findings_file"]).read_text(encoding="utf-8"))
    assert record["status"] == "success"
    assert record["reviewer"] == {key: candidates["reviewer"][key] for key in ("model", "runtime", "provenance")}
    assert record["timing"]["started_at"] == candidates["timing"]["started_at"]
    assert record["base"] == candidates["base"] and record["reviewed_head"] == candidates["reviewed_head"]
    assert record["outputs"]["review_sha256"] == sha256(Path(completed["review_file"]))
    assert record["outputs"]["findings_sha256"] == sha256(Path(completed["findings_file"]))
    assert record["inputs"]["diff"]["added"] + record["inputs"]["diff"]["deleted"] == 1
    suffix = Path(result["state_file"]).parent.name.rsplit("-", 1)[1]
    assert Path(result["run_record"]).name.endswith(f"-observed-model-{suffix}.json")


def test_complete_retried_after_refusals_records_the_saved_review(
    prepared: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    # 成功したレビューが failed のまま残ると、loop の照合が保存済みの成果を見つけられずに止まる（Issue #1213）
    result = review_run.prepare(prepared["args"])
    mark_reviewed(result)
    findings = Path(result["findings_draft"])
    valid = json.loads(findings.read_text(encoding="utf-8"))
    argv = ["complete", "--state", result["state_file"]]

    # 1 回目: draft の書式の検査が拒否する（Issue の実例: coverage.read[0]: must be a string）
    findings.write_text(json.dumps({**valid, "coverage": {**valid["coverage"], "read": [1]}}), encoding="utf-8")
    assert review_run.main(argv) == 1
    first = json.loads(capsys.readouterr().out)
    first_record = only_record(prepared["parent"])
    assert first["status"] == "failed" and first_record["status"] == "failed"
    assert first_record["outputs"] is None

    # 2 回目: 別の不備で拒否する。記録は 2 回目の失敗の理由を持つ
    findings.write_text(json.dumps({**valid, "coverage": {**valid["coverage"], "read": []}}), encoding="utf-8")
    assert review_run.main(argv) == 1
    second = json.loads(capsys.readouterr().out)
    second_record = only_record(prepared["parent"])
    assert second["status"] == "failed"
    assert second_record["reason"] != first_record["reason"]
    assert second_record["reason"] == second["reason"]

    # 3 回目: 直した draft で保存する。記録は success で、outputs が保存された成果を指す
    findings.write_text(json.dumps(valid, ensure_ascii=False), encoding="utf-8")
    assert review_run.main(argv) == 0
    third = json.loads(capsys.readouterr().out)
    record = only_record(prepared["parent"])
    assert third["status"] == "success"
    assert (record["status"], record["failed_at"], record["reason"]) == ("success", None, None)
    assert record["outputs"]["review_sha256"] == sha256(Path(third["review_file"]))
    assert record["outputs"]["findings_sha256"] == sha256(Path(third["findings_file"]))


def test_symlinked_review_directory_refuses_to_start(prepared: dict[str, Any], tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    reviews = prepared["parent"] / "reviews" / "example" / "syncer"
    reviews.mkdir(parents=True)
    (reviews / "#7-feature").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(review_run.Rejected):
        review_run.prepare(prepared["args"])
    assert list(elsewhere.iterdir()) == []
    assert not (tmp_path / "sessions").exists() or list((tmp_path / "sessions").iterdir()) == []


# --- ランナーの観測値（attach-runner） ------------------------------------------------------------------------------


def batch_result(
    path: Path,
    *,
    agent_id: str = "fixture-reviewer",
    request_id: str = "request-7",
    state: Any = "success",
    effort: str | None = "high",
) -> Path:
    attempt = Attempt(
        agent_id=agent_id,
        state=state,
        identity=Identity(model="observed-model", effort=effort, session_id="session-1", cli_version="9.9.9"),
        exit_code=0,
        elapsed_seconds=12.5,
        stop_confirmed=True,
    )
    batch = BatchResult(
        run_id="run-568",
        state="success",
        assignments={"inspect": [agent_id]},
        results=[
            Result(
                request_id=request_id,
                role="inspect",
                requested_agent=agent_id,
                actual_agent=agent_id,
                state=state,
                attempts=[attempt],
            )
        ],
        outside_changes=[],
        elapsed_seconds=13.0,
        artifact_dir=path.parent,
    )
    path.write_text(batch.model_dump_json(), encoding="utf-8")
    return path


def attach(source: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, Any]]:
    code = review_run.main(["attach-runner", "--result", str(source)])
    return code, json.loads(capsys.readouterr().out)


def completed_review(prepared: dict[str, Any]) -> dict[str, Any]:
    result = review_run.prepare(prepared["args"])
    mark_reviewed(result)
    assert review_run.complete(argparse.Namespace(state=result["state_file"]))["status"] == "success"
    return result


def test_attach_runner_writes_the_runner_block_once_and_keeps_provenance(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = completed_review(prepared)
    before = only_record(prepared["parent"])
    source = batch_result(tmp_path / "result.json", effort=None)
    code, first = attach(source, capsys)
    assert code == 0 and first["status"] == "success"
    assert first["attached"] == [result["run_record"]] and first["unmatched_count"] == 0
    after = only_record(prepared["parent"])
    identity = after["runner"]["identity"]
    assert (identity["model"], identity["session_id"], identity["cli_version"]) == (
        "observed-model",
        "session-1",
        "9.9.9",
    )
    assert after["reviewer"] == before["reviewer"]
    assert {key: value for key, value in after.items() if key != "runner"} == {
        key: value for key, value in before.items() if key != "runner"
    }
    code, second = attach(source, capsys)
    assert code == 0 and second["attached"] == [] and second["unchanged"] == [result["run_record"]]


def test_attach_runner_rejects_conflicting_values_without_writing(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    completed_review(prepared)
    assert attach(batch_result(tmp_path / "first.json", effort=None), capsys)[0] == 0
    written = only_record(prepared["parent"])
    code, payload = attach(batch_result(tmp_path / "second.json", effort="high"), capsys)
    assert code == 1 and payload["status"] == "failed" and payload["conflicts"] and payload["reason"]
    assert payload["attached"] == []
    assert only_record(prepared["parent"]) == written


def test_attach_runner_reports_attempts_without_a_record(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    completed_review(prepared)
    before = only_record(prepared["parent"])
    code, payload = attach(batch_result(tmp_path / "result.json", agent_id="other-reviewer"), capsys)
    assert code == 0 and payload["attached"] == [] and payload["unmatched_count"] == 1
    assert only_record(prepared["parent"]) == before


def test_attach_runner_marks_a_timed_out_attempt_on_the_started_record(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    review_run.prepare(prepared["args"])
    code, payload = attach(batch_result(tmp_path / "result.json", state="timed_out"), capsys)
    assert code == 0 and len(payload["attached"]) == 1
    record = only_record(prepared["parent"])
    assert record["status"] == "started" and record["runner"]["attempt"]["state"] == "timed_out"


def test_attach_runner_skips_files_outside_the_record_layout(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    completed_review(prepared)
    original = run_records(prepared["parent"])[0]
    content = original.read_bytes()
    original.unlink()
    # symlink の階層の下・形式の違う JSON・ディレクトリと PR 番号の合わない記録は、どれも書き先にしない
    linked = prepared["parent"] / "reviews" / "example" / "linked"
    linked.mkdir(parents=True)
    (linked / original.parent.parent.name).symlink_to(original.parent.parent, target_is_directory=True)
    (original.parent / "notes.json").write_text(json.dumps({"kind": "planning"}), encoding="utf-8")
    other_runs = linked.parent / "syncer" / "#8-other" / "runs"
    other_runs.mkdir(parents=True)
    (other_runs / original.name).write_bytes(content)
    code, payload = attach(batch_result(tmp_path / "result.json"), capsys)
    assert code == 0 and payload["attached"] == [] and payload["skipped"] == 3
    assert json.loads((other_runs / original.name).read_text(encoding="utf-8"))["runner"] is None


def _granted(lines: tuple[str, ...], path: object) -> int:
    """``path`` で始まる行（``<path>: <説明>`` か ``<path> and ...``）の数。"""
    return sum(line.startswith((f"{path}:", f"{path} ")) for line in lines)


def test_helper_write_exceptions_keep_the_parent_git_directory_closed_for_a_separate_source(tmp_path: Path) -> None:
    """--source-root が親と別の repository なら、親の Git ディレクトリ全体は許可しない（#658）。"""
    tool_root, parent = tmp_path / "tool", tmp_path / "parent"
    parent_git, source_git = parent / ".git", tmp_path / "project" / ".git"
    lines = review_run.helper_write_exceptions(
        tool_root=tool_root,
        parent=parent,
        parent_git=parent_git,
        review_dir=f"{parent}/reviews/example/syncer/#7-*",
        number=7,
        source_git=source_git,
    )
    assert _granted(lines, parent_git) == 0
    assert _granted(lines, source_git) == 1


# --- 停止確認済みで未着手のセッションの退役（Issue #798） -----------------------------------------------------


def stopped_review(prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    result = review_run.prepare(prepared["args"])
    code, _payload = attach(batch_result(tmp_path / "stopped.json", state="awaiting_authentication"), capsys)
    assert code == 0
    return result


def failed_cleanup_args(result: dict[str, Any], **kwargs: Any) -> argparse.Namespace:
    return argparse.Namespace(state=result["state_file"], strict_reap=True, allow_failed=True, **kwargs)


def test_failed_retirement_removes_only_the_stopped_pristine_session(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Removing the failed-retirement branch would leave the detached worktree and ref behind.
    result = stopped_review(prepared, tmp_path, capsys)
    findings = Path(result["findings_draft"])
    findings.write_text(json.dumps(json.loads(findings.read_text()), indent=4), encoding="utf-8")
    record = Path(result["run_record"])
    before = record.read_bytes()
    cleaned = review_run.workspace.cleanup(failed_cleanup_args(result))
    assert cleaned["retirement"] == "failed"
    assert cleaned["stop_evidence"]["source"] == "runner"
    assert not Path(result["state_file"]).parent.exists()
    assert result["worktree"] not in git(prepared["source"], "worktree", "list", "--porcelain")
    assert not git(prepared["source"], "for-each-ref", "refs/pr-review/7")
    assert record.read_bytes() == before
    assert not (prepared["parent"] / result["destination"]).exists()


def test_failed_retirement_keeps_edited_candidates(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Representative edit: checking only empty findings/coverage would silently discard timing work.
    result = stopped_review(prepared, tmp_path, capsys)
    findings = Path(result["findings_draft"])
    document = json.loads(findings.read_text())
    document["timing"]["waiting_seconds"] = 3
    findings.write_text(json.dumps(document), encoding="utf-8")
    before = findings.read_bytes()
    with pytest.raises(review_run.workspace.WorkspaceError):
        review_run.workspace.cleanup(failed_cleanup_args(result, operator_confirmed_stopped="停止を確認した"))
    assert findings.read_bytes() == before
    assert result["worktree"] in git(prepared["source"], "worktree", "list", "--porcelain")


@pytest.mark.parametrize("prepared", [1], indirect=True)
def test_failed_retirement_keeps_candidates_with_boolean_pr_number(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Python's True == 1 must not let edited candidate metadata authorize deletion.
    result = stopped_review(prepared, tmp_path, capsys)
    findings = Path(result["findings_draft"])
    document = json.loads(findings.read_text(encoding="utf-8"))
    document["pr"]["number"] = True
    findings.write_text(json.dumps(document), encoding="utf-8")
    before = findings.read_bytes()
    registrations = git(prepared["source"], "worktree", "list", "--porcelain")
    refs = git(prepared["source"], "for-each-ref", "refs/pr-review/")
    with pytest.raises(review_run.workspace.WorkspaceError):
        review_run.workspace.cleanup(failed_cleanup_args(result))
    assert findings.read_bytes() == before
    assert Path(result["state_file"]).is_file()
    assert git(prepared["source"], "worktree", "list", "--porcelain") == registrations
    assert git(prepared["source"], "for-each-ref", "refs/pr-review/") == refs


@pytest.mark.parametrize("artifact", ["draft", "previous", "unknown", "dirty", "symlink"])
def test_failed_retirement_keeps_unsaved_session_data(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str], artifact: str
) -> None:
    # Never fall back to saved-review deletion when the failed branch sees session data.
    result = stopped_review(prepared, tmp_path, capsys)
    session = Path(result["state_file"]).parent
    if artifact == "draft":
        retained = Path(result["draft"])
        retained.write_text("finished review", encoding="utf-8")
        destination = prepared["parent"] / result["destination"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(retained.read_bytes())
    elif artifact == "previous":
        retained = session / "review-backup" / "previous-review.md"
        retained.write_text("earlier review", encoding="utf-8")
    elif artifact == "dirty":
        retained = Path(result["worktree"]) / "README.md"
        retained.write_text("unsaved edit", encoding="utf-8")
    elif artifact == "symlink":
        retained = Path(result["findings_draft"])
        elsewhere = tmp_path / "candidates.json"
        retained.rename(elsewhere)
        retained.symlink_to(elsewhere)
    else:
        retained = session / "notes.txt"
        retained.write_text("unfinished investigation", encoding="utf-8")
    before = retained.read_bytes()
    with pytest.raises(review_run.workspace.WorkspaceError):
        review_run.workspace.cleanup(failed_cleanup_args(result, operator_confirmed_stopped="子プロセスの終了を確認"))
    assert retained.read_bytes() == before
    assert Path(result["state_file"]).exists()
    assert result["worktree"] in git(prepared["source"], "worktree", "list", "--porcelain")


@pytest.mark.parametrize(
    "evidence", ["none", "not-stopped", "success", "other-binding", "other-session", "other-head", "symlink"]
)
def test_failed_retirement_requires_its_own_stopped_failed_runner(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str], evidence: str
) -> None:
    # Trusting a model's fail, another record, or exit0 alone would remove a live session.
    result = stopped_review(prepared, tmp_path, capsys)
    path = Path(result["run_record"])
    document = json.loads(path.read_text())
    if evidence == "none":
        review_run.fail_review(prepared["parent"], review_run.workspace.load_state(result["state_file"])[1], "stopped")
        document = json.loads(path.read_text())
        document["runner"] = None
    elif evidence == "not-stopped":
        document["runner"]["attempt"]["stop_confirmed"] = False
    elif evidence == "success":
        document["runner"]["attempt"]["state"] = "success"
    elif evidence == "other-binding":
        document["reviewer"]["provenance"]["request_id"] = "another-request"
    elif evidence == "other-head":
        document["pr_head"] = "f" * 40
    elif evidence == "other-session":
        state_file = Path(result["state_file"])
        state = json.loads(state_file.read_text())
        other = path.with_name(path.stem[:-8] + "deadbeef.json")
        other.write_bytes(path.read_bytes())
        state["run_context"]["run_record"] = str(other.relative_to(prepared["parent"]))
        state_file.write_text(json.dumps(state), encoding="utf-8")
    else:
        elsewhere = tmp_path / "run.json"
        path.rename(elsewhere)
        path.symlink_to(elsewhere)
    if evidence != "symlink":
        path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(review_run.workspace.WorkspaceError):
        review_run.workspace.cleanup(failed_cleanup_args(result))
    assert Path(result["state_file"]).exists()
    assert Path(result["findings_draft"]).exists()
    assert result["worktree"] in git(prepared["source"], "worktree", "list", "--porcelain")


def test_failed_retirement_operator_reason_only_replaces_stop_evidence(prepared: dict[str, Any]) -> None:
    # Explicit parent confirmation permits a non-runner abandoned session, not an implicit model fail.
    result = review_run.prepare(prepared["args"])
    reason = "子と孫の終了を確認した。\n担当者: テスト操作員"
    cleaned = review_run.workspace.cleanup(failed_cleanup_args(result, operator_confirmed_stopped=reason))
    assert cleaned["stop_evidence"] == {"source": "operator", "reason": reason}
    assert cleaned["session_dir"] == str(Path(result["state_file"]).parent)
    assert not Path(result["worktree"]).exists()


@pytest.mark.parametrize("registration", ["removed", "prunable", "locked", "wrong-path"])
def test_failed_retirement_only_accepts_absent_worktree_without_registration(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str], registration: str
) -> None:
    # A missing directory does not prove Git has relinquished its locked/prunable registration.
    result = stopped_review(prepared, tmp_path, capsys)
    worktree = Path(result["worktree"])
    if registration in {"removed", "wrong-path"}:
        git(prepared["source"], "worktree", "remove", str(worktree))
    else:
        if registration == "locked":
            git(prepared["source"], "worktree", "lock", str(worktree))
        shutil.rmtree(worktree)
    if registration == "wrong-path":
        state_file = Path(result["state_file"])
        state = json.loads(state_file.read_text())
        state["worktree"] = str(worktree.parent / "other-worktree")
        state_file.write_text(json.dumps(state), encoding="utf-8")
    if registration == "removed":
        review_run.workspace.cleanup(failed_cleanup_args(result))
        assert not Path(result["state_file"]).parent.exists()
    else:
        before = git(prepared["source"], "worktree", "list", "--porcelain")
        with pytest.raises(review_run.workspace.WorkspaceError):
            review_run.workspace.cleanup(failed_cleanup_args(result))
        assert Path(result["findings_draft"]).is_file()
        assert git(prepared["source"], "worktree", "list", "--porcelain") == before


@pytest.mark.parametrize("cleanup_mode", ["failed", "saved", "saved-strict"])
def test_cleanup_keeps_session_clone_used_by_another_worktree(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str], cleanup_mode: str
) -> None:
    # Deleting a clone with another registration destroys that worktree's private commits and index.
    prepared["args"].source_root = None
    if cleanup_mode == "failed":
        result = stopped_review(prepared, tmp_path, capsys)
        args = failed_cleanup_args(result)
    else:
        result = review_run.prepare(prepared["args"])
        mark_reviewed(result)
        review_run.workspace.save(argparse.Namespace(state=result["state_file"], findings=True))
        args = argparse.Namespace(state=result["state_file"], strict_reap=cleanup_mode == "saved-strict")
    session = Path(result["state_file"]).parent
    clone = session / "repo"
    elsewhere = tmp_path / "moved worktree\n調査中"
    if cleanup_mode == "failed":
        git(clone, "worktree", "move", result["worktree"], str(elsewhere))
    else:
        git(clone, "worktree", "add", "--detach", str(elsewhere), prepared["head"])
    readme = elsewhere / "README.md"
    readme.write_text("unpublished investigation\n", encoding="utf-8")
    git(elsewhere, "add", "README.md")
    git(elsewhere, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "local investigation")
    local_commit = git(elsewhere, "rev-parse", "HEAD")
    readme.write_text("staged follow-up\n", encoding="utf-8")
    git(elsewhere, "add", "README.md")
    staged = git(elsewhere, "diff", "--cached")
    registrations = git(clone, "worktree", "list", "--porcelain")
    refs = git(clone, "for-each-ref")
    retained = {Path(result[key]): Path(result[key]).read_bytes() for key in ("state_file", "findings_draft")}

    with pytest.raises(review_run.workspace.WorkspaceError):
        review_run.workspace.cleanup(args)
    assert {path: path.read_bytes() for path in retained} == retained
    assert git(clone, "worktree", "list", "--porcelain") == registrations
    assert git(clone, "for-each-ref") == refs
    assert git(elsewhere, "rev-parse", "HEAD") == local_commit
    assert git(elsewhere, "diff", "--cached") == staged
    assert readme.read_text(encoding="utf-8") == "staged follow-up\n"
    with pytest.raises(review_run.workspace.WorkspaceError):
        review_run.workspace.check_reap_candidate(args)


def test_failed_retirement_rechecks_under_the_save_lock(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Reusing preflight results would miss data written before the delete lock was acquired.
    result = stopped_review(prepared, tmp_path, capsys)
    args = failed_cleanup_args(result)
    review_run.workspace.check_reap_candidate(args)
    original = review_run.workspace.review_save_lock
    retained = Path(result["state_file"]).parent / "late-note.txt"

    @contextmanager
    def changed_before_lock(parent: Path) -> Any:
        with original(parent):
            retained.write_text("arrived before cleanup", encoding="utf-8")
            yield

    monkeypatch.setattr(review_run.workspace, "review_save_lock", changed_before_lock)
    with pytest.raises(review_run.workspace.WorkspaceError):
        review_run.workspace.cleanup(args)
    assert retained.read_text() == "arrived before cleanup"
    assert result["worktree"] in git(prepared["source"], "worktree", "list", "--porcelain")


@pytest.mark.parametrize("clone", [False, True])
def test_failed_retirement_cli_uses_only_stdlib_and_preserves_repinned_ref(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str], clone: bool
) -> None:
    # Importing the runner's Pydantic-based writer would break periodic cleanup without site-packages.
    if clone:
        prepared["args"].source_root = None
    result = stopped_review(prepared, tmp_path, capsys)
    Path(result["findings_draft"]).unlink()
    if not clone:
        git(prepared["source"], "update-ref", "refs/pr-review/7", git(prepared["source"], "rev-parse", "main"))
    workspace = SCRIPT.with_name("pr_review_workspace.py")
    for command in ("reap-check", "cleanup"):
        flags = ["--strict-reap"] if command == "cleanup" else []
        run = subprocess.run(
            [sys.executable, "-S", str(workspace), command, "--state", result["state_file"], "--allow-failed", *flags],
            check=True,
            capture_output=True,
            text=True,
        )
        assert json.loads(run.stdout)["retirement"] == "failed"
    assert not Path(result["state_file"]).parent.exists()
    if not clone:
        assert git(prepared["source"], "rev-parse", "refs/pr-review/7") == git(prepared["source"], "rev-parse", "main")


def test_failed_retirement_keeps_context_with_nonimmutable_fields(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Overwriting scaffold keys while rebuilding it must not conceal corrupted prepare context.
    result = stopped_review(prepared, tmp_path, capsys)
    state_file = Path(result["state_file"])
    state = json.loads(state_file.read_text())
    state["run_context"]["immutable"]["timing"] = {"note": "unexpected saved context"}
    state_file.write_text(json.dumps(state), encoding="utf-8")
    with pytest.raises(review_run.workspace.WorkspaceError):
        review_run.workspace.cleanup(failed_cleanup_args(result))
    assert state_file.exists()
    assert result["worktree"] in git(prepared["source"], "worktree", "list", "--porcelain")


def test_failed_retirement_cli_reports_operator_reason_and_retained_targets(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # A refused deletion must still report the confirmation and retained paths to the caller.
    result = stopped_review(prepared, tmp_path, capsys)
    retained = Path(result["state_file"]).parent / "unfinished.txt"
    retained.write_text("work in progress", encoding="utf-8")
    reason = "全子プロセスの停止を確認\n操作員による確認"
    code = review_run.workspace.main(
        [
            "cleanup",
            "--strict-reap",
            "--allow-failed",
            "--state",
            result["state_file"],
            "--operator-confirmed-stopped",
            reason,
        ]
    )
    output = capsys.readouterr()
    assert code != 0
    assert output.out
    payload = json.loads(output.out)
    assert payload["operator_confirmed_stopped"] == reason
    assert payload["retained_paths"]["worktree"] == result["worktree"]
    assert retained.read_text() == "work in progress"
    assert result["worktree"] in git(prepared["source"], "worktree", "list", "--porcelain")


# --- 親の after_run による退役（Issue #798 Task 2） ---------------------------------------------------------


def after_run_attach(source: Path, parent: Path, *, temp_root: Path | None = None) -> dict[str, Any]:
    """Execute the real hook/CLI against the fixture's main checkout and temporary root."""
    launcher = (
        "import importlib.util, os, sys; from pathlib import Path; "
        f"os.environ['TMPDIR'] = {str(source.parent / 'sessions')!r}; "
        f"spec = importlib.util.spec_from_file_location('hook_review_run', {str(SCRIPT)!r}); "
        "module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); "
        f"module.workspace.load_review_target().default_parent_root = lambda: Path({str(parent)!r}); "
        "raise SystemExit(module.main(sys.argv[1:]))"
    )
    command = [sys.executable, "-c", launcher, "attach-runner", "--result", "{result}"]
    if temp_root is not None:
        command.extend(["--temp-root", str(temp_root)])
    reports = hooks.run_after_run([command], result_path=source, cwd=parent, cancel=threading.Event())
    assert reports[0]["state"] == "success", Path(str(reports[0]["stderr_path"])).read_text()
    return json.loads(Path(str(reports[0]["stdout_path"])).read_text())


def test_after_run_retires_only_its_stopped_pristine_session(prepared: dict[str, Any], tmp_path: Path) -> None:
    # Omitting retirement leaks the worktree; scanning worker payload paths would delete the sibling.
    result = review_run.prepare(prepared["args"])
    request = json.loads(prepared["request_path"].read_text())
    request["request_id"] = "not-this-attempt"
    prepared["request_path"].write_text(json.dumps(request), encoding="utf-8")
    sibling = review_run.prepare(prepared["args"])
    source = batch_result(tmp_path / "result.json", state="awaiting_authentication")
    payload = json.loads(source.read_text())
    payload["results"][0]["attempts"][0]["payload"] = {
        "state_file": sibling["state_file"],
        "session_dir": str(Path(sibling["state_file"]).parent),
    }
    source.write_text(json.dumps(payload), encoding="utf-8")
    attached = after_run_attach(source, prepared["parent"])
    assert not Path(result["state_file"]).parent.exists()
    assert Path(sibling["state_file"]).exists()
    assert sibling["worktree"] in git(prepared["source"], "worktree", "list", "--porcelain")
    record = json.loads(Path(result["run_record"]).read_text())
    assert record["runner"]["attempt"]["stop_confirmed"] is True
    assert record["status"] == "started" and record["outputs"] is None
    assert any(item["session_dir"] == str(Path(result["state_file"]).parent) for item in attached["retired"])
    assert not (prepared["parent"] / result["destination"]).exists()
    # A repeated hook keeps the diagnostics and cannot reclaim another session.
    before = Path(result["run_record"]).read_bytes()
    after_run_attach(source, prepared["parent"])
    assert Path(result["run_record"]).read_bytes() == before
    assert Path(sibling["state_file"]).exists()


def test_after_run_retires_a_review_that_recorded_its_own_failure(
    prepared: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The runner calls fail's collected JSON a success; reading that as review success leaks the session.
    result = review_run.prepare(prepared["args"])
    argv = ["fail", "--state", result["state_file"], "--request", str(prepared["request_path"]), "--reason", "中断"]
    assert review_run.main(argv) == 1
    capsys.readouterr()
    attached = after_run_attach(batch_result(tmp_path / "result.json", state="success"), prepared["parent"])
    record = json.loads(Path(result["run_record"]).read_text())
    assert record["status"] == "failed" and record["runner"]["attempt"]["state"] == "success"
    assert not Path(result["state_file"]).parent.exists()
    assert result["worktree"] not in git(prepared["source"], "worktree", "list", "--porcelain")
    assert any(item["session_dir"] == str(Path(result["state_file"]).parent) for item in attached["retired"])


def test_after_run_custom_root_keeps_partial_draft_without_failing_attachment(
    prepared: dict[str, Any], tmp_path: Path
) -> None:
    # Ignoring the CLI root leaks the pristine session; treating helper refusal as success loses the draft.
    prepared["args"].temp_root = str(tmp_path / "custom-root")
    pristine = review_run.prepare(prepared["args"])
    partial = review_run.prepare(prepared["args"])
    draft = Path(partial["draft"])
    draft.write_text("調査中の所見\nまだ未完了", encoding="utf-8")
    before = draft.read_bytes()
    source = batch_result(tmp_path / "result.json", state="awaiting_authentication")
    attached = after_run_attach(source, prepared["parent"], temp_root=Path(prepared["args"].temp_root))
    assert attached["status"] == "success" and len(attached["attached"]) == 2
    assert not Path(pristine["state_file"]).parent.exists()
    assert draft.read_bytes() == before and Path(partial["state_file"]).exists()
    assert partial["worktree"] in git(prepared["source"], "worktree", "list", "--porcelain")
    assert any(item["session_dir"] == str(draft.parent.parent) and item["reason"] for item in attached["retained"])
    assert json.loads(Path(partial["run_record"]).read_text())["runner"]["attempt"]["stop_confirmed"] is True


def test_attach_runner_conflict_inhibits_all_retirement(prepared: dict[str, Any], tmp_path: Path) -> None:
    # A stored failed runner is not proof that this conflicting attachment was accepted.
    first = review_run.prepare(prepared["args"])
    second = review_run.prepare(prepared["args"])
    original = batch_result(tmp_path / "first.json", state="timed_out", effort=None)
    # An explicit non-session root attaches diagnostics without retiring either fixture session.
    review_run.record.attach_runner(original, prepared["parent"], temp_root=tmp_path / "no-sessions-here")
    # Leave a planned write too: a conflict anywhere must prevent both writing and retiring it.
    second_record = Path(second["run_record"])
    document = json.loads(second_record.read_text())
    document["runner"] = None
    second_record.write_text(json.dumps(document), encoding="utf-8")
    before = {path: path.read_bytes() for path in run_records(prepared["parent"])}
    attached = review_run.record.attach_runner(
        batch_result(tmp_path / "conflicting.json", state="timed_out", effort="high"),
        prepared["parent"],
        temp_root=Path(prepared["args"].temp_root),
    )
    assert attached["status"] == "failed" and attached["conflicts"]
    assert attached["retired"] == [] and attached["retained"]
    for result in (first, second):
        assert Path(result["state_file"]).exists()
        assert result["worktree"] in git(prepared["source"], "worktree", "list", "--porcelain")
    assert {path: path.read_bytes() for path in before} == before


def test_attach_runner_requires_session_to_point_back_to_attached_record(
    prepared: dict[str, Any], tmp_path: Path
) -> None:
    # A different timestamp can share the suffix; helper validation alone accepts its own pinned record.
    result = review_run.prepare(prepared["args"])
    state_path = Path(result["state_file"])
    state = json.loads(state_path.read_text())
    original = Path(result["run_record"])
    document = json.loads(original.read_text())
    stamp = "2026-10-01T00:00:00Z"
    renamed = original.with_name(stamp.replace("-", "").replace(":", "") + "-" + original.name.partition("-")[2])
    # Move both prepare context and scaffold timing so the sibling record is otherwise valid.
    document["timing"]["started_at"] = stamp
    state["run_context"]["started_at"] = stamp
    state["run_context"]["run_record"] = renamed.relative_to(prepared["parent"]).as_posix()
    candidates = Path(result["findings_draft"])
    scaffold = json.loads(candidates.read_text())
    scaffold["timing"].update(started_at=stamp, finished_at=stamp)
    # The other record has a stopped runner, but is not matched by this batch.
    document["reviewer"]["provenance"]["request_id"] = "not-this-attempt"
    state["run_context"]["binding"]["request_id"] = "not-this-attempt"
    state["run_context"]["reviewer"]["provenance"]["request_id"] = "not-this-attempt"
    state["run_context"]["immutable"]["reviewer"]["provenance"]["request_id"] = "not-this-attempt"
    state_path.write_text(json.dumps(state), encoding="utf-8")
    scaffold["reviewer"]["provenance"]["request_id"] = "not-this-attempt"
    candidates.write_text(json.dumps(scaffold), encoding="utf-8")
    source = batch_result(tmp_path / "result.json", state="timed_out")
    attempt = BatchResult.model_validate_json(source.read_text()).results[0].attempts[0]
    document["runner"] = review_run.record.runner_block(attempt)
    renamed.write_text(json.dumps(document), encoding="utf-8")
    # Prove the helper could retire this session using the unrelated evidence if reverse lookup were omitted.
    assert review_run.workspace.check_reap_candidate(failed_cleanup_args(result))["retirement"] == "failed"
    attached = review_run.record.attach_runner(
        tmp_path / "result.json", prepared["parent"], temp_root=Path(prepared["args"].temp_root)
    )
    assert attached["status"] == "success" and attached["attached"] == [str(original)]
    assert attached["retired"] == [] and attached["retained"][0]["reason"]
    assert state_path.exists() and candidates.exists()
    assert result["worktree"] in git(prepared["source"], "worktree", "list", "--porcelain")


def test_attach_runner_does_not_use_saved_cleanup_for_a_successful_review(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Without the parent status guard, allow_failed's saved-review branch can reclaim a successful session.
    result = review_run.prepare(prepared["args"])
    mark_reviewed(result)

    # Defer only complete's cleanup so the real successful artifacts/record remain alongside their session.
    def defer_cleanup(_args: argparse.Namespace) -> dict[str, Any]:
        return {}

    with monkeypatch.context() as deferred:
        deferred.setattr(review_run.workspace, "cleanup", defer_cleanup)
        completed = review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert completed["status"] == "success" and Path(result["state_file"]).exists()
    before = {Path(completed[key]): Path(completed[key]).read_bytes() for key in ("review_file", "findings_file")}
    attached = review_run.record.attach_runner(
        batch_result(tmp_path / "result.json", state="timed_out"),
        prepared["parent"],
        temp_root=Path(prepared["args"].temp_root),
    )
    assert attached["status"] == "success" and attached["attached"]
    assert attached["retired"] == attached["retained"] == []
    assert Path(result["state_file"]).exists()
    assert result["worktree"] in git(prepared["source"], "worktree", "list", "--porcelain")
    assert {path: path.read_bytes() for path in before} == before


def test_after_run_does_not_block_reading_a_special_session_state(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Reading a FIFO before the strict helper inspects the session would hang unattended after_run.
    result = review_run.prepare(prepared["args"])
    state_path = Path(result["state_file"])
    state_path.rename(state_path.with_suffix(".backup"))
    os.mkfifo(state_path)
    monkeypatch.setattr(hooks, "AFTER_RUN_DEADLINE_SECONDS", 3.0)
    attached = after_run_attach(
        batch_result(tmp_path / "result.json", state="timed_out"),
        prepared["parent"],
        temp_root=Path(prepared["args"].temp_root),
    )
    assert attached["status"] == "success" and attached["attached"]
    assert attached["retired"] == [] and attached["retained"][0]["reason"]
    assert state_path.exists() and Path(result["findings_draft"]).exists()


# --- 並行する agy attempt の帰属 -----------------------------------------------------------------------------------


@pytest.mark.usefixtures("outside_runner")
def test_parallel_agy_attempts_keep_their_own_identity_from_prepare_to_acceptance(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """異なる model/session の正常な 2 プロセスを runner で並行実行し、途中の prepare の観測と
    停止後の identity が同じ attempt に帰属することを実行して確かめる。caller の照合も同じ値で通る。
    """
    import time

    identities = [(f"agy-model-{uuid.uuid4().hex}", f"conversation-{uuid.uuid4().hex}") for _ in range(2)]
    agents: dict[str, Agent] = {}
    for index, (model, session) in enumerate(identities):
        directory = tmp_path / f"cli-{index}"
        cli = write_agy_cli(directory)
        (directory / "scenario.json").write_text(
            json.dumps(
                {
                    "scenario": "success",
                    "observed_model": model,
                    "conversation_id": session,
                    "hold": {
                        "ready": str(tmp_path / f"ready-{index}"),
                        "release": str(tmp_path / f"release-{index}"),
                    },
                    "response_file": str(tmp_path / f"response-{index}.json"),
                }
            ),
            encoding="utf-8",
        )
        agents[f"agy-{index}"] = Agent(runtime="agy", command=[sys.executable, str(cli)], model=model)
    config = Config(
        agents=agents,
        roles={"inspect": Role(writes=False, deadline_seconds=120.0, result_shape="json")},
        workflows={"review": Workflow(assignments={"inspect": Assignment(agents=["agy-0", "agy-1"])})},
    )
    batches: list[BatchResult] = []
    errors: list[BaseException] = []

    def run_batch() -> None:
        try:
            batches.append(
                run_workflow(
                    config,
                    "review",
                    "PR をレビューする",
                    prepared["source"],
                    concurrency=2,
                    output_dir=tmp_path / "runner-output",
                )
            )
        except BaseException as error:  # noqa: BLE001 - スレッドの失敗を本体で報告する
            errors.append(error)

    thread = threading.Thread(target=run_batch)
    thread.start()
    completed: dict[str, dict[str, Any]] = {}
    try:
        args = prepared["args"]
        args.runtime = "agy"
        args.model_name = None
        deadline = time.monotonic() + 60
        for index, (model, session) in enumerate(identities):
            ready = tmp_path / f"ready-{index}"
            while not ready.exists():
                if not thread.is_alive():
                    raise AssertionError(f"runner batch ended before init: {errors}")
                if time.monotonic() > deadline:
                    raise TimeoutError(f"agy attempt {index} did not reach init")
                time.sleep(0.02)
            attempt = Path(ready.read_text(encoding="utf-8"))
            request = Request.model_validate_json((attempt / "request.json").read_text(encoding="utf-8"))
            # 実行中の同じ attempt だけを prepare が観測する（並行する他 attempt の値を取り込まない）
            monkeypatch.chdir(attempt / "worktree")
            args.request = str(attempt / "request.json")
            result = review_run.prepare(args)
            assert result["status"] == "prepared", result
            assert result["reviewer"]["model"] == model
            assert result["reviewer"]["provenance"]["session_id"] == session
            observed = observe_agy_identity(attempt / "request.json", work_dir=attempt / "worktree")
            assert (observed.model, observed.session_id) == (model, session)
            mark_reviewed(result)
            done = review_run.complete(argparse.Namespace(state=result["state_file"]))
            assert done["status"] == "success", done
            assert done["agent_id"] == request.agent_id
            (tmp_path / f"response-{index}.json").write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
            completed[request.agent_id] = done
    finally:
        for index in range(2):
            (tmp_path / f"release-{index}").write_text("go", encoding="utf-8")
        thread.join(timeout=120)
    assert not thread.is_alive()
    assert errors == []
    batch = batches[0]
    assert batch.state == "success"
    review_dir = prepared["parent"] / "reviews" / "example" / "syncer" / "#7-feature"
    for result in batch.results:
        index = int(result.actual_agent.removeprefix("agy-"))
        model, session = identities[index]
        attempt = result.attempts[-1]
        # 停止後の identity は同じ attempt の prepare の観測と一致する
        assert (attempt.identity.model, attempt.identity.session_id) == (model, session)
        assert attempt.payload == completed[result.actual_agent]
        record = review_run.record.read(Path(completed[result.actual_agent]["run_record"]))
        assert record["reviewer"]["model"] == model
        assert record["reviewer"]["provenance"]["session_id"] == session
        # caller の受け入れ照合も同じ attempt の観測と成果で通る
        review_identity.validate_result(
            result,
            runtime="agy",
            repository=REPOSITORY,
            pr_number=7,
            pr_head=prepared["head"],
            reviewed_head=prepared["head"],
            review_dir=review_dir,
        )
        # attempt 一式が内部整合でも、外側の Result の request_id が別実行なら受け入れない（取り違え）
        with pytest.raises(ValueError):
            review_identity.validate_result(
                result.model_copy(update={"request_id": "request-of-another-run"}),
                runtime="agy",
                repository=REPOSITORY,
                pr_number=7,
                pr_head=prepared["head"],
                reviewed_head=prepared["head"],
                review_dir=review_dir,
            )


# --- 完全な応答と実行記録の照合（Issue #1352） ----------------------------------------------------------------------


def test_complete_payload_pointing_at_another_attempts_artifacts_is_rejected(prepared: dict[str, Any]) -> None:
    """補う欄の無い完全な応答でも、同じ試行の実行記録が指す成果と違う成果を指せば受け付けない。

    別の試行が同じ binding で保存した成果の対（内容は形式どおり）に payload が向いていると、
    成果の対の検査だけでは通ってしまう。実行記録の outputs と照合して拒否する。
    """
    result = review_run.prepare(prepared["args"])
    mark_reviewed(result)
    done = review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert done["status"] == "success", done
    review_dir = prepared["parent"] / "reviews" / "example" / "syncer" / "#7-feature"
    attempt = Attempt(
        agent_id="fixture-reviewer",
        state="success",
        identity=Identity(model="observed-model", session_id="session-1"),
        exit_code=0,
        elapsed_seconds=1.0,
        stop_confirmed=True,
        payload=done,
        request_path=prepared["request_path"],
    )
    target = {
        "actual_agent": "fixture-reviewer",
        "review_dir": review_dir,
        "repository": REPOSITORY,
        "pr_number": 7,
        "pr_head": prepared["head"],
        "reviewed_head": prepared["head"],
    }
    # 記録と同じ成果を指す完全な応答は受け付ける
    accepted = review_identity.supplement_payload(attempt, **target)
    assert accepted.fields == ()

    # 別の試行が保存した成果の対を作る（同じ binding、形式どおりの名前と内容）
    review = Path(done["review_file"])
    candidates = Path(done["findings_file"])
    other_review = review.with_name("other-attempt.md")
    shutil.copyfile(review, other_review)
    other_candidates = candidates.with_name(f"other-attempt-{prepared['head'][:12]}.json")
    document = json.loads(candidates.read_text(encoding="utf-8"))
    document["reviewer"]["review_file"] = other_review.name
    other_candidates.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    pointing_elsewhere = attempt.model_copy(
        update={"payload": {**done, "review_file": str(other_review), "findings_file": str(other_candidates)}}
    )
    with pytest.raises(review_identity.PayloadRejected) as rejected:
        review_identity.supplement_payload(pointing_elsewhere, **target)
    assert any(problem.field == "run_record" for problem in rejected.value.problems)


# --- 司令塔自身の自己レビュー（Issue #1344） -----------------------------------------------------------------------


def write_document(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def controller_slot(prepared: dict[str, Any], tmp_path: Path) -> dict[str, Any]:
    """ループの計画中のサイクルで、run_roles.py が self の自己レビューの 1 回枠を使った後の状態を置く。

    run.json・cycle-<n>.json・lock.json は loop.py、予約の証跡と roles.json は run_roles.py が書く形にする。
    """
    source, head = prepared["source"], prepared["head"]
    (source / "fix.txt").write_text("unpushed fix\n", encoding="utf-8")
    git(source, "add", "fix.txt")
    git(source, "commit", "-m", "adopted fix")
    revision = git(source, "rev-parse", "HEAD")
    review_dir = prepared["parent"] / "reviews" / "example" / "syncer" / "#7-feature"
    pr = {"repository": REPOSITORY, "number": 7}
    url = f"https://github.com/{REPOSITORY}/pull/7"
    loop = {"schema": "pr-review-fix-loop/v1"}
    run_dir = review_dir / "loop" / "run-1344"
    write_document(
        review_dir / "loop" / "lock.json",
        {**loop, "kind": "lock", "run_id": "run-1344", "pr": {**pr, "url": url}, "run_dir": str(run_dir)},
    )
    write_document(
        run_dir / "run.json",
        {
            **loop,
            "kind": "run",
            "run_id": "run-1344",
            "pr": {**pr, "url": url},
            "controller": {"model": "agy-unobserved", "runtime": "agy", "model_source": "unobserved"},
            "state": "running",
        },
    )
    write_document(
        run_dir / "cycle-1.json",
        {**loop, "kind": "cycle", "run_id": "run-1344", "cycle": 1, "head": head, "state": "planning"},
    )
    planner: dict[str, Any] = {
        "model": "agy-unobserved",
        "runtime": "agy",
        "provenance": {
            "agent_id": "self",
            "role": "decide",
            "provider": "unknown",
            "effort": "unknown",
            "session_id": "unknown",
            "cli_version": "unknown",
            "run_id": "unknown",
            "request_id": "unknown",
            "skills": [],
        },
    }
    planning = review_dir / "verified" / f"{head[:12]}.planning.json"
    write_document(
        planning,
        {
            "schema": "review-findings/v2",
            "kind": "planning",
            "pr": pr,
            "reviewed_head": head,
            "planner": planner,
            "verified_file": f"verified/{head[:12]}.json",
            "stages": {"decide_seconds": None, "fix_seconds": None, "fix_check_seconds": []},
            "fix_checks": [],
            "outcome": "stopped",
            "comment_id": None,
            "activities": [{"stage": "pre_push_review", "actor": planner, "seconds": None, "waiting_seconds": None}],
            "rework": [],
        },
    )
    round_dir = tmp_path / "round-1"
    output = round_dir / "self-review"
    request_id = uuid.uuid4().hex
    batch = BatchResult(
        run_id="batch-1344",
        state="self",
        assignments={"self-review": ["self"], "fix-check": ["self"]},
        results=[
            Result(
                request_id=request_id,
                role="self-review",
                requested_agent="self",
                actual_agent="self",
                state="self",
                attempts=[],
            ),
            Result(
                request_id=uuid.uuid4().hex,
                role="fix-check",
                requested_agent="self",
                actual_agent="self",
                state="self",
                attempts=[],
            ),
        ],
        outside_changes=[],
        elapsed_seconds=0.5,
        artifact_dir=output,
    )
    identity = {"pr": pr, "source_head": head, "revision": revision}
    write_document(
        output / "roles.json",
        {
            "request": {
                **identity,
                "repository": str(source),
                "prompt": {"self-review": "review", "fix-check": "check"},
            },
            "batch": batch.model_dump(mode="json"),
            "self_prompts": {"self-review": "review the whole PR", "fix-check": "check the fixes"},
            "review_changes": None,
            "recovery": None,
            "review_identity": [],
            "self_review": [],
            "runner_attachment": None,
            "rejection": None,
        },
    )
    write_document(
        planning.with_name(planning.name + ".reservation"),
        {
            "schema": "review-fix-planning/self-review-reservation/v1",
            "owner_id": str(round_dir),
            **identity,
            "output_dir": str(output),
            "assignments": {
                "self-review": {"agents": ["self"], "fallback": []},
                "fix-check": {"agents": ["self"], "fallback": []},
            },
        },
    )
    argv = [
        "prepare",
        "--pr",
        url,
        "--runtime",
        "agy",
        "--self-review-planning",
        str(planning),
        "--self-review-owner",
        str(round_dir),
        "--review-commit",
        revision,
        "--source-root",
        str(source),
        "--records-comments",
        str(prepared["comments"]),
        "--temp-root",
        str(tmp_path / "sessions"),
    ]
    return {"argv": argv, "review_dir": review_dir, "request_id": request_id, "revision": revision}


def files_under(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def test_controller_self_review_refuses_a_slot_reserved_by_another_round(
    prepared: dict[str, Any], tmp_path: Path
) -> None:
    # 前の run や単独実行が残した同じ HEAD の枠を取り違えると、司令塔自身の binding を誤った成果に付ける。
    slot = controller_slot(prepared, tmp_path)
    argv = list(slot["argv"])
    argv[argv.index("--self-review-owner") + 1] = str(tmp_path / "another-round")
    with pytest.raises(review_run.Rejected) as refusal:
        review_run.prepare(review_run.parser().parse_args(argv))
    assert refusal.value.action == "fix_invocation"
    assert run_records(prepared["parent"]) == []
    assert not (tmp_path / "sessions").exists() or list((tmp_path / "sessions").iterdir()) == []
    # 枠を予約した ROUND_DIR なら同じ入力で準備できる（拒否の理由が所有の違いだけであることを確かめる）
    assert review_run.prepare(review_run.parser().parse_args(slot["argv"]))["status"] == "prepared"


def test_controller_self_review_saves_its_own_binding_for_an_unpushed_commit(
    prepared: dict[str, Any], tmp_path: Path
) -> None:
    # agy の司令塔はモデルを観測できず --request も無い。binding が unknown のまま保存されると、
    # 後段の照合が司令塔自身の成果と単独の /pr-review の成果を区別できない。
    slot = controller_slot(prepared, tmp_path)
    result = review_run.prepare(review_run.parser().parse_args(slot["argv"]))
    assert result["status"] == "prepared"
    assert result["reviewed_head"] == slot["revision"]
    mark_reviewed(result)
    completed = review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert completed["status"] == "success"
    binding = {"run_id": "batch-1344", "request_id": slot["request_id"], "agent_id": "self", "role": "self-review"}
    review_file, findings_file = Path(completed["review_file"]), Path(completed["findings_file"])
    candidates = json.loads(findings_file.read_text(encoding="utf-8"))
    markdown = review_file.read_text(encoding="utf-8")
    execution = json.loads(markdown.split("<!-- pr-review:execution -->\n```json\n", 1)[1].split("\n```", 1)[0])
    record = only_record(prepared["parent"])
    for reviewer in (candidates["reviewer"], execution["reviewer"], record["reviewer"]):
        assert {key: reviewer["provenance"][key] for key in binding} == binding
        assert reviewer["runtime"] == "agy"
        assert reviewer["model"] == record["reviewer"]["model"] != "unknown"
    assert (record["status"], record["runner"]) == ("success", None)
    assert record["reviewed_head"] == candidates["reviewed_head"] == slot["revision"]
    assert record["outputs"]["review_sha256"] == sha256(review_file)
    assert record["outputs"]["findings_sha256"] == sha256(findings_file)
    assert candidates["reviewer"]["review_file"] == review_file.name
    for path in (review_file, findings_file):
        assert path.parent in {slot["review_dir"], slot["review_dir"] / "findings"}
        assert "--self--" in path.name


def test_controller_self_review_withdraws_the_saved_review_when_its_record_cannot_be_finalized(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 記録を確定できないまま成果が残ると、同じ PR の以後の run が保存済み成果の照合で止まり続ける。
    slot = controller_slot(prepared, tmp_path)
    result = review_run.prepare(review_run.parser().parse_args(slot["argv"]))
    mark_reviewed(result)
    before = files_under(slot["review_dir"])

    def disk_full(_path: Path, _value: dict[str, Any]) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(review_run.record.workspace, "write_json", disk_full)
    with pytest.raises(review_run.Rejected) as refusal:
        review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert refusal.value.action == "stop"
    assert files_under(slot["review_dir"]) == before


def test_controller_self_review_without_a_loop_needs_a_standalone_round_record(
    prepared: dict[str, Any], tmp_path: Path
) -> None:
    # lock が解放されただけのループの予約を単独実行として受け付けると、ループの照合を飛ばしてしまう。
    slot = controller_slot(prepared, tmp_path)
    (slot["review_dir"] / "loop" / "lock.json").unlink()
    round_dir = tmp_path / "round-1"
    record = slot["review_dir"] / "verified" / "round-dirs" / "round-1.json"
    base = {
        "schema": "review-fix-planning/round-dir/v1",
        "round_dir": str(round_dir),
        "pr": f"{REPOSITORY}#7",
        "created_at": "2026-11-27T00:00:00Z",
    }
    write_document(record, {**base, "run": str(slot["review_dir"] / "loop" / "run-1344"), "cycle": 1})
    with pytest.raises(review_run.Rejected):
        review_run.prepare(review_run.parser().parse_args(slot["argv"]))
    assert run_records(prepared["parent"]) == []
    write_document(record, {**base, "run": str(round_dir), "cycle": None})
    assert review_run.prepare(review_run.parser().parse_args(slot["argv"]))["status"] == "prepared"


# --- 単独の司令塔のレビュー（Issue #1345） -------------------------------------------------------------------------


def standalone_agy(prepared: dict[str, Any]) -> argparse.Namespace:
    args = prepared["args"]
    args.request, args.runtime, args.model_name = None, "agy", None
    return args


def test_standalone_agy_prepare_refuses_inside_a_runner_attempt(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # runner の試行が --request を省いても、司令塔の単独レビューとして保存させない。
    args = standalone_agy(prepared)
    monkeypatch.setenv("AGENT_RUNNER_DEPTH", "1")
    with pytest.raises(review_run.Rejected) as refusal:
        review_run.prepare(args)
    assert refusal.value.action == "fix_invocation"
    assert run_records(prepared["parent"]) == []
    assert not (tmp_path / "sessions").exists() or list((tmp_path / "sessions").iterdir()) == []
    monkeypatch.delenv("AGENT_RUNNER_DEPTH")
    result = review_run.prepare(args)  # runner の外なら同じ入力で準備できる
    assert (result["agent_id"], result["role"]) == ("self", "pr-review")
    assert result["reviewer"]["model"] == "agy-unobserved"


def test_standalone_agy_complete_withdraws_only_its_own_outputs_when_the_record_fails(
    prepared: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # 記録を確定できない成果が残ると、全 HEAD の検査が後続の計画とループを止める。
    # 同じモデルの別のレビューが本文を上書きしていても、自分の候補一覧だけは取り消す。
    review_dir = prepared["parent"] / "reviews" / "example" / "syncer" / "#7-feature"
    overwrite = False
    original_save = review_run.workspace.save

    def save_then_overwrite(*args: Any, **kwargs: Any) -> Any:
        saved = original_save(*args, **kwargs)
        if overwrite:
            Path(saved["destination"]).write_text("a later review of another head\n", encoding="utf-8")
        return saved

    def record_fails(*_args: Any, **_kwargs: Any) -> str:
        return "run record not updated: disk full"

    monkeypatch.setattr(review_run.workspace, "save", save_then_overwrite)
    monkeypatch.setattr(review_run, "finalize_self_record", record_fails)

    result = review_run.prepare(standalone_agy(prepared))
    mark_reviewed(result)
    before = files_under(review_dir)
    with pytest.raises(review_run.Rejected) as refusal:
        review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert refusal.value.action == "stop"
    assert files_under(review_dir) == before

    overwrite = True
    result = review_run.prepare(standalone_agy(prepared))
    mark_reviewed(result)
    with pytest.raises(review_run.Rejected) as refusal:
        review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert refusal.value.action == "stop"
    assert list((review_dir / "findings").glob("*.json")) == []
    saved_reviews = [path.read_text(encoding="utf-8") for path in review_dir.glob("*.md")]
    assert saved_reviews == ["a later review of another head\n"]
