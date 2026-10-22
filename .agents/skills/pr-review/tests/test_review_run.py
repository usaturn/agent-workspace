from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from tools.agent_runner.models import Attempt, BatchResult, Identity, Request, Result
from tools.test_support.dsh import write_session

SCRIPT = Path(__file__).parents[1] / "scripts" / "review_run.py"
SPEC = importlib.util.spec_from_file_location("review_run", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
review_run = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review_run)
REPOSITORY = "example/syncer"


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def prepared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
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
    git(source, "push", str(remote), "main", "feature", "feature:refs/pull/7/head")
    git(source, "remote", "add", "origin", f"https://github.com/{REPOSITORY}.git")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{remote.as_uri()}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", f"https://github.com/{REPOSITORY}.git")
    target = review_run.workspace.load_review_target()

    def live_pr(repository: str, number: int, *, runner: Any = None) -> Any:
        assert (repository, number) == (REPOSITORY, 7)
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
    request = Request(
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
    request_path.write_text(request.model_dump_json(), encoding="utf-8")
    comments = tmp_path / "comments.json"
    comments.write_text("[]", encoding="utf-8")
    argv = [
        "prepare",
        "--pr",
        f"https://github.com/{REPOSITORY}/pull/7",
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


def parent_input(prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    args = review_run.parser().parse_args(
        [
            "prepare-parent",
            "--pr",
            prepared["args"].pr,
            "--source-root",
            str(prepared["source"]),
            "--records-comments",
            str(prepared["comments"]),
            "--output-dir",
            str(tmp_path / "parent-input"),
        ]
    )
    args.requirements = {"pr": {"body": "日本語のPR本文\n", "closingIssuesReferences": []}, "issues": []}
    descriptor = review_run.prepare_parent(args)
    request = Request.model_validate_json(prepared["request_path"].read_text())
    request.prompt = "日本語の依頼\n```json\n" + json.dumps({"parent_pr_data": descriptor}) + "\n```\n"
    prepared["request_path"].write_text(request.model_dump_json())
    prepared["args"].runtime = "dsh"
    prepared["args"].model_name = None
    prepared["args"].temp_root = str(prepared["request_path"].parent / "dsh" / "tmp")
    home = tmp_path / "identity"
    write_session(home, prepared["caller"], provider="commandcode", model="actual/model")
    for key, value in {
        "DSH_HOME": str(home),
        "DSH_SESSION_ID": "session-test",
        "DSH_SHELL": "1",
        "DSH_PROFILE": "headless",
    }.items():
        monkeypatch.setenv(key, value)
    for key in ("GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    return descriptor


def staged_batch(prepared: dict[str, Any], staged: dict[str, Any]) -> BatchResult:
    request = Request.model_validate_json(prepared["request_path"].read_text())
    return BatchResult(
        run_id=request.run_id,
        state="success",
        assignments={"inspect": [request.agent_id]},
        results=[
            Result(
                request_id=request.request_id,
                role="inspect",
                requested_agent=request.agent_id,
                actual_agent=request.agent_id,
                state="success",
                attempts=[
                    Attempt(
                        agent_id=request.agent_id,
                        state="success",
                        identity=Identity(
                            provider="commandcode", model="actual/model", effort="high", session_id="session-test"
                        ),
                        exit_code=0,
                        elapsed_seconds=1.0,
                        stop_confirmed=True,
                        work_dir=prepared["caller"],
                        request_path=prepared["request_path"],
                        payload=staged,
                    )
                ],
            )
        ],
        outside_changes=[],
        elapsed_seconds=1.0,
        artifact_dir=prepared["request_path"].parent,
    )


def test_parent_bundle_from_shallow_checkout_is_complete(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = prepared["source"]
    for index in range(2):
        (source / "README.md").write_text(f"change {index}\n")
        git(source, "add", "README.md")
        git(source, "commit", "-m", f"change {index}")
    prepared["head"] = git(source, "rev-parse", "HEAD")
    git(source, "push", str(prepared["remote"]), "+feature:feature", "+feature:refs/pull/7/head")
    target = review_run.workspace.load_review_target()
    original = target.fetch_pull_request

    def current_pr(repository: str, number: int, **kwargs: Any) -> Any:
        return original(repository, number, **kwargs)._replace(head_sha=prepared["head"])

    monkeypatch.setattr(target, "fetch_pull_request", current_pr)
    shallow = tmp_path / "shallow-source"
    subprocess.run(
        ["git", "clone", "--quiet", "--depth=1", "--no-single-branch", source.as_uri(), str(shallow)], check=True
    )
    git(shallow, "remote", "set-url", "origin", f"https://github.com/{REPOSITORY}.git")
    before = (shallow / ".git" / "shallow").read_bytes()
    prepared["source"] = shallow
    parent_input(prepared, tmp_path, monkeypatch)
    result = review_run.prepare(prepared["args"])
    assert result["status"] == "prepared", result.get("reason")
    assert (shallow / ".git" / "shallow").read_bytes() == before
    mark_reviewed(result)
    staged = review_run.complete(argparse.Namespace(state=result["state_file"]))
    batch = staged_batch(prepared, staged)
    review_run.finalize_parent_batch(batch)
    payload = batch.results[0].attempts[0].payload
    assert isinstance(payload, dict) and payload["status"] == "success", payload


def fake_requirements_gh(pr: Any, issues: dict[tuple[str, str], Any]) -> tuple[Any, list[list[str]]]:
    """parent_requirements の gh。値が例外なら送出し、文字列ならそのまま、それ以外は JSON にして返す。"""
    calls: list[list[str]] = []

    def answer(value: Any) -> str:
        if isinstance(value, Exception):
            raise value
        return value if isinstance(value, str) else json.dumps(value)

    def github(argv: list[str]) -> str:
        calls.append(argv)
        if argv[:3] == ["gh", "pr", "view"]:
            return answer(pr)
        if argv[:3] == ["gh", "issue", "view"]:
            return answer(issues[(argv[argv.index("--repo") + 1], argv[3])])
        raise AssertionError(argv)

    return github, calls


ACCEPTED_BODY = "日本語の説明\n複数行の本文\nCloses #42\nother/repo#333333 は別リポジトリの裸参照\n"
ISSUE_42 = {"body": "受け入れ条件\n第二行", "comments": [{"body": "承認済み"}]}


def test_parent_preparation_collects_pr_and_referenced_issues(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = "usaturn/other-repo"
    body = f"Closes #42\n日本語\n背景色は `#999999` にする\n参照: https://github.com/{other}/issues/5\n"

    def github(argv: list[str]) -> str:
        if argv[:3] == ["gh", "pr", "view"]:
            return json.dumps(
                {
                    "body": body,
                    "closingIssuesReferences": [{"number": 42, "url": f"https://github.com/{REPOSITORY}/issues/42"}],
                }
            )
        if argv[:3] == ["gh", "issue", "view"]:
            key = (argv[argv.index("--repo") + 1], argv[3])
            if key == (REPOSITORY, "42"):
                return json.dumps({"body": "実入力の条件\n第二行", "comments": [{"body": "承認済み"}]})
            if key == (other, "5"):
                return json.dumps({"body": "別リポジトリの条件", "comments": []})
            if key == (REPOSITORY, "999999"):
                raise review_run.workspace.WorkspaceError("gh failed: GraphQL: Could not resolve to an issue")
        raise AssertionError(argv)

    monkeypatch.setattr(review_run, "command", github)
    args = review_run.parser().parse_args(
        [
            "prepare-parent",
            "--pr",
            prepared["args"].pr,
            "--source-root",
            str(prepared["source"]),
            "--records-comments",
            str(prepared["comments"]),
            "--output-dir",
            str(tmp_path / "requirements"),
        ]
    )
    descriptor = review_run.prepare_parent(args)
    snapshot = json.loads(Path(descriptor["path"]).read_text())
    requirements = snapshot["requirements"]
    assert requirements["pr"]["body"] == body
    issues = {(item["repository"], item["number"]): item for item in requirements["issues"]}
    # 本文のフル URL が指す別リポジトリの Issue も集める
    assert set(issues) == {(REPOSITORY, 42), (other, 5)}
    assert issues[(REPOSITORY, 42)]["body"] == "実入力の条件\n第二行"
    # 色の #数字 は Issue として読めない。親準備は止めず、理由付きの未取得として子へ渡す
    assert [(item["repository"], item["number"]) for item in requirements["unavailable"]] == [(REPOSITORY, 999999)]


def test_parent_requirements_unavailable_issue_does_not_abort(monkeypatch: pytest.MonkeyPatch) -> None:
    addition = "背景色は `#333333` にする\n"
    failing = (REPOSITORY, "333333")
    unresolved = review_run.workspace.WorkspaceError("gh failed: GraphQL: Could not resolve (token ghp_secretvalue)")
    github, calls = fake_requirements_gh(
        {"body": ACCEPTED_BODY + addition, "closingIssuesReferences": []},
        {(REPOSITORY, "42"): ISSUE_42, failing: unresolved},
    )
    monkeypatch.setattr(review_run, "command", github)
    requirements = review_run.parent_requirements(f"https://github.com/{REPOSITORY}/pull/7", REPOSITORY, 7)
    assert requirements["pr"]["body"] == ACCEPTED_BODY + addition
    assert requirements["issues"] == [{"repository": REPOSITORY, "number": 42, **ISSUE_42}]
    [unavailable] = requirements["unavailable"]
    assert (unavailable["repository"], str(unavailable["number"])) == failing
    assert isinstance(unavailable["reason"], str) and unavailable["reason"]
    # gh の出力は理由に写さない（秘密値が混ざりうる）
    assert "ghp_secretvalue" not in json.dumps(requirements)
    # 別リポジトリの裸参照 owner/repo#N は取得しない
    assert sorted(call[3] for call in calls if call[:3] == ["gh", "issue", "view"]) == sorted(["42", failing[1]])


@pytest.mark.parametrize(
    "pr",
    [
        review_run.workspace.WorkspaceError("gh failed: API unavailable"),
        {"body": "本文", "closingIssuesReferences": [{"url": "https://example.com/issues/1"}]},
    ],
    ids=["api", "closing-url"],
)
def test_parent_requirements_required_pr_failure_still_aborts(monkeypatch: pytest.MonkeyPatch, pr: Any) -> None:
    github, _calls = fake_requirements_gh(pr, {})
    monkeypatch.setattr(review_run, "command", github)
    with pytest.raises(review_run.FAILURES):
        review_run.parent_requirements(f"https://github.com/{REPOSITORY}/pull/7", REPOSITORY, 7)


@pytest.mark.parametrize("changed", ["request_pr", "request_head"])
def test_parent_input_rejects_unbound_or_changed_data(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed: str
) -> None:
    descriptor = parent_input(prepared, tmp_path, monkeypatch)
    if changed == "request_pr":
        prepared["args"].pr = f"https://github.com/{REPOSITORY}/pull/8"
    else:
        request = Request.model_validate_json(prepared["request_path"].read_text())
        request.prompt = "```json\n" + json.dumps({"parent_pr_data": descriptor, "pr_head": "0" * 40}) + "\n```\n"
        prepared["request_path"].write_text(request.model_dump_json())
    with pytest.raises((RuntimeError, ValueError, OSError)):
        review_run.prepare(prepared["args"])
    assert not list(prepared["parent"].glob("reviews/**/*.md"))


@pytest.mark.parametrize("changed", ["draft", "stage_metadata", "request", "stop", "identity"])
def test_parent_finalize_refuses_stale_or_untrusted_staging(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed: str
) -> None:
    parent_input(prepared, tmp_path, monkeypatch)
    result = review_run.prepare(prepared["args"])
    assert result["status"] == "prepared", result.get("reason")
    mark_reviewed(result)
    staged = review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert staged["status"] == "staged"
    batch = staged_batch(prepared, staged)
    if changed == "draft":
        Path(result["draft"]).write_text("changed after staging")
    elif changed == "stage_metadata":
        draft = Path(result["draft"])
        draft.write_text(draft.read_text() + "\n追記\n")
        state_file = Path(result["state_file"])
        state = json.loads(state_file.read_text())
        state["run_context"]["staged"]["draft_sha256"] = hashlib.sha256(draft.read_bytes()).hexdigest()
        state_file.write_text(json.dumps(state))
    elif changed == "request":
        request = Request.model_validate_json(prepared["request_path"].read_text())
        request.request_id = "other-request"
        prepared["request_path"].write_text(request.model_dump_json())
    elif changed == "stop":
        batch.results[0].attempts[0].stop_confirmed = False
    else:
        batch.results[0].attempts[0].identity.model = "other-model"
    review_run.finalize_parent_batch(batch)
    payload = batch.results[0].attempts[0].payload
    assert isinstance(payload, dict) and payload["status"] == "failed", payload
    assert not Path(result["destination"]).exists()
    assert Path(result["worktree"]).exists()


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


def test_dsh_prepare_complete_records_live_identity(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = "commandcode"
    parent_input(prepared, tmp_path, monkeypatch)
    home = tmp_path / "dsh"
    write_session(home, prepared["caller"], provider=provider, model="actual/model")
    for key, value in {
        "DSH_HOME": str(home),
        "DSH_SESSION_ID": "session-test",
        "DSH_PROFILE": "headless",
        "DSH_SHELL": "1",
        "PI_PROVIDER": "parent",
        "PI_MODEL": "wrong-parent",
    }.items():
        monkeypatch.setenv(key, value)
    prepared["args"].runtime = "dsh"
    prepared["args"].model_name = None
    result = review_run.prepare(prepared["args"])
    assert result["status"] == "prepared"
    # A sandboxed reviewer must not mutate the shared source's Git directory.
    state = json.loads(Path(result["state_file"]).read_text())
    assert state["target_kind"] == "clone"
    assert Path(state["target_root"]).is_relative_to(Path(result["state_file"]).parent)
    reviewer = result["reviewer"]
    assert reviewer["model"] == "actual/model"
    assert reviewer["runtime"] == "dsh"
    assert reviewer["provenance"]["provider"] == provider
    assert reviewer["provenance"]["effort"] == "high"
    assert reviewer["provenance"]["session_id"] == "session-test"
    mark_reviewed(result)
    staged = review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert staged["status"] == "staged", staged
    batch = staged_batch(prepared, staged)
    batch.results[0].attempts[0].identity.provider = provider
    review_run.finalize_parent_batch(batch)
    completed = batch.results[0].attempts[0].payload
    assert isinstance(completed, dict) and completed["status"] == "success", completed
    assert completed["cleanup"] == "success"
    document = json.loads(Path(str(completed["findings_file"])).read_text())
    assert document["reviewer"] == reviewer
    execution_record = json.loads(Path(str(completed["run_record"])).read_text())
    assert execution_record["reviewer"]["model"] == "actual/model"


def test_dsh_complete_refuses_a_changed_live_route(
    prepared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent_input(prepared, tmp_path, monkeypatch)
    home = tmp_path / "dsh"
    write_session(home, prepared["caller"])
    for key, value in {
        "DSH_HOME": str(home),
        "DSH_SESSION_ID": "session-test",
        "DSH_PROFILE": "headless",
        "DSH_SHELL": "1",
    }.items():
        monkeypatch.setenv(key, value)
    prepared["args"].runtime = "dsh"
    prepared["args"].model_name = None
    result = review_run.prepare(prepared["args"])
    mark_reviewed(result)
    write_session(home, prepared["caller"], model="changed-model")
    completed = review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert completed["status"] == "failed"
    assert completed["cleanup"] == "not_attempted"
    assert not Path(result["destination"]).exists()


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
    assert Path(result["state_file"]).exists()


def test_prepare_rejects_wrong_request_workdir_and_shape(prepared: dict[str, Any]) -> None:
    value = json.loads(prepared["request_path"].read_text(encoding="utf-8"))
    value["work_dir"] = str(prepared["source"])
    prepared["request_path"].write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(review_run.workspace.WorkspaceError):
        review_run.prepare(prepared["args"])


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


def test_complete_reports_saved_but_uncleaned_result_as_failure(
    prepared: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = review_run.prepare(prepared["args"])
    mark_reviewed(result)

    def cleanup_failure(_args: argparse.Namespace) -> None:
        raise review_run.workspace.WorkspaceError("cleanup refused")

    monkeypatch.setattr(review_run.workspace, "cleanup", cleanup_failure)
    completed = review_run.complete(argparse.Namespace(state=result["state_file"]))
    assert completed["status"] == "failed"
    assert completed["cleanup"] == "failed"
    assert completed["retained_paths"]["worktree"] == result["worktree"]
    assert Path(completed["review_file"]).is_file()
    assert Path(completed["findings_file"]).is_file()
    assert Path(result["state_file"]).exists()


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


def test_symlinked_review_directory_refuses_to_start(prepared: dict[str, Any], tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    reviews = prepared["parent"] / "reviews" / "example" / "syncer"
    reviews.mkdir(parents=True)
    (reviews / "#7-feature").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(review_run.workspace.WorkspaceError):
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
