"""設定役割の実行・回数制限・fix-check受取を実Gitとfake adapterで確かめる。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import pytest

from tools.agent_runner import Config, ConfigError, RunnerError, liveness
from tools.agent_runner.adapters import Adapter, AdapterContext, AdapterOutcome, Capabilities, LaunchSpec
from tools.agent_runner.models import Agent, Assignment, BatchResult, Identity, Receipt, Role, Runtime, Workflow
from tools.agent_runner.runner import EXCEPTIONS_HEADING

pytest_plugins = ("tools.test_support.plugin",)
# 偽の担当だけを起動するので、runner の担当（AGENT_RUNNER_DEPTH=1）の中でもテストの中だけ depth を外す
pytestmark = pytest.mark.usefixtures("outside_runner")

HELPER = Path(__file__).resolve().parents[1] / "scripts/run_roles.py"
SPEC = importlib.util.spec_from_file_location("planning_roles", HELPER)
assert SPEC is not None and SPEC.loader is not None
mod: Any = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = mod
SPEC.loader.exec_module(mod)

PROGRAM = """
import json, pathlib, sys
request = json.load(sys.stdin)
receipt = {key: request[key] for key in ('schema_version','run_id','request_id','agent_id','role')}
payloads = {
    'self-review': {'status': 'failed', 'reason': 'fixture'},
    'fix-check': {'verified': {}, 'inventory': {}},
}
receipt.update(status='success', payload=payloads.get(request['role'], {'role': request['role']}))
pathlib.Path(sys.argv[1]).write_text(json.dumps(receipt))
"""


class FakeAdapter:
    capabilities = Capabilities()

    def __init__(self) -> None:
        self.requests: list[Any] = []

    def __call__(self, runtime: str) -> FakeAdapter:
        return self

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        self.requests.append(context.request)
        return LaunchSpec(
            argv=(*context.agent.command, str(context.receipt_path)),
            stdin=context.request.model_dump_json().encode(),
        )

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        identity = Identity(model=context.agent.model, session_id="fake-session")
        if not context.receipt_path.exists():
            return AdapterOutcome(identity=identity, state="response_failed")
        return AdapterOutcome(Receipt.model_validate_json(context.receipt_path.read_bytes()), identity)


def config(self_review: str = "self", fix_check: str = "self") -> Config:
    """``a``・``b`` は pi、``c`` は codex の担当（どれも fake adapter で動く）。"""
    runtimes: dict[str, Runtime] = {"a": "pi", "b": "pi", "c": "codex"}
    return Config(
        agents={
            name: Agent(runtime=runtime, command=[sys.executable, "-c", PROGRAM], model=name)
            for name, runtime in runtimes.items()
        },
        roles={
            name: Role(writes=name == "implement", deadline_seconds=20.0, result_shape="json")
            for name in ("implement", "self-review", "fix-check")
        },
        workflows={
            "fix": Workflow(
                assignments={
                    "implement": Assignment(agents=["a"]),
                    "self-review": Assignment(agents=[self_review]),
                    "fix-check": Assignment(agents=[fix_check]),
                }
            )
        },
    )


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def make_inputs(tmp_path: Path) -> tuple[dict[str, Any], Path, dict[str, Any]]:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "fixture")
    git(repo, "config", "user.name", "Fixture")
    git(repo, "config", "user.email", "fixture@example.invalid")
    git(repo, "commit", "-qm", "base", "--allow-empty")
    source = git(repo, "rev-parse", "HEAD")
    git(repo, "commit", "-qm", "fix", "--allow-empty")
    target = git(repo, "rev-parse", "HEAD")
    request = {
        "repository": str(repo),
        "source_head": source,
        "revision": target,
        "pr": {"repository": "usaturn/maatlog-poc", "number": 900},
        "prompt": {
            name: f"{name}: inspect all assigned committed input" for name in ("implement", "self-review", "fix-check")
        },
    }
    actor: dict[str, Any] = {
        "model": "fixture",
        "runtime": "pi",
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
    planning = tmp_path / "verified" / f"{source[:12]}.planning.json"
    planning.parent.mkdir()
    planning.write_text(
        json.dumps(
            {
                "schema": "review-findings/v2",
                "kind": "planning",
                "pr": request["pr"],
                "reviewed_head": source,
                "planner": actor,
                "verified_file": f"verified/{source[:12]}.json",
                "stages": {"decide_seconds": None, "fix_seconds": None, "fix_check_seconds": []},
                "fix_checks": [],
                "outcome": "stopped",
                "comment_id": None,
                "activities": [],
                "rework": [],
            }
        )
    )
    review_dir = tmp_path / "fix-staging"
    review_dir.mkdir()
    verified_file = review_dir / "verified-input.json"
    verified_file.write_text(
        json.dumps(
            {
                "schema": "review-findings/v1",
                "kind": "verified",
                "mode": "cycle",
                "pr": request["pr"],
                "reviewed_head": source,
                "base": source,
                "verifier": {"model": "fixture", "runtime": "pi"},
                "skill": {"path": ".agents/skills/review-verify/SKILL.md", "sha256": "0" * 64},
                "timing": {"started_at": "2026-10-08T06:00:00Z", "finished_at": "2026-10-08T06:00:00Z", "seconds": 0},
                "inputs": [],
                "coverage": {"closed": [], "remaining": []},
                "findings": [],
                "accuracy": {"reviewers": [], "find_seconds": {}, "verify_seconds": 0},
            }
        )
    )
    fix_input = {
        "repository": str(repo),
        "from": source,
        "to": target,
        "fix_ids": ["fixture#H-1@" + source[:12]],
        "fix_sections": "## Fix\nCorrect the introduced defect; relevant checks passed.",
        "verified_file": str(verified_file),
        "review_dir": str(review_dir),
    }
    return request, planning, fix_input


@pytest.fixture
def inputs(tmp_path: Path) -> tuple[dict[str, Any], Path, dict[str, Any]]:
    return make_inputs(tmp_path)


def launch(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path, selected: Config, **kwargs: Any
) -> Any:
    request, planning, fix_input = inputs
    return mod.run(
        selected, "self-review", request, tmp_path / "run", planning_file=planning, fix_input=fix_input, **kwargs
    )


def exception_lines(prompt: str) -> list[str]:
    """runner の作業範囲の指示（最初の空行まで）のうち、例外の見出しの後の行。"""
    scope = prompt.split("\n\n", 1)[0].splitlines()
    return [line.removeprefix("- ") for line in scope[scope.index(EXCEPTIONS_HEADING) + 1 :]]


@pytest.fixture
def parent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """親の main worktree。fixture の repository とは別の Git ディレクトリ（プロジェクトの PR と同じ形）。"""
    root = tmp_path / "parent"
    root.mkdir()
    git(root, "init", "-q")
    monkeypatch.setattr(mod.review_target, "default_parent_root", lambda: root)
    return root


def test_external_review_roles_list_their_write_exceptions_with_the_role(tmp_path: Path, parent: Path) -> None:
    """runner は全役割に同じ一覧を付けるので、外部の担当ごとの行は役割を名指しして分かれる（#658）。

    予約は 1 回だけなので、割り当てごとに別の inputs で実行し、結果どうしを比べる。
    """

    def lines_for(name: str, selected: Config) -> list[list[str]]:
        adapter = FakeAdapter()
        (tmp_path / name).mkdir()
        launch(make_inputs(tmp_path / name), tmp_path / name, selected, adapter_loader=adapter)
        # 実行ごとに repository の場所が違うので、その接頭辞を除いて比べる
        return [
            [line.replace(str(tmp_path / name), "") for line in exception_lines(request.prompt)]
            for request in adapter.requests
        ]

    both = lines_for("both", config("a", "b"))
    review_only = lines_for("review", config("a", "self"))
    check_only = lines_for("check", config("self", "b"))
    assert len(both) == 2 and both[0] == both[1]
    assert len(review_only) == 1 and len(check_only) == 1
    review, check = set(review_only[0]), set(check_only[0])
    assert review and check
    assert set(both[0]) == review | check
    assert not review & check
    assert all("self-review" in line for line in review)
    assert all("fix-check" in line for line in check)


def test_unresolved_parent_stops_before_reserving_the_review(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unresolved() -> Path:
        raise mod.review_target.TargetError(2, "no parent main worktree")

    monkeypatch.setattr(mod.review_target, "default_parent_root", unresolved)
    with pytest.raises(mod.RoleInputError):
        launch(inputs, tmp_path, config("a", "self"), adapter_loader=FakeAdapter())
    assert json.loads(inputs[1].read_text())["activities"] == []
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize("assigned", [("self", "self"), ("a", "b"), ("a", "self")])
def test_single_call_uses_both_review_roles_and_retains_self_instructions(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    assigned: tuple[str, str],
) -> None:
    original = mod.run_workflow
    calls: list[dict[str, Any]] = []

    def counted(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(mod, "run_workflow", counted)
    adapter = FakeAdapter()
    batch = launch(inputs, tmp_path, config(*assigned), adapter_loader=adapter)
    assert len(calls) == 1 and calls[0]["concurrency"] == 2
    assert {result.role for result in batch.results} == {"self-review", "fix-check"}
    assert len(adapter.requests) == sum(name != "self" for name in assigned)
    saved = json.loads((batch.artifact_dir / "roles.json").read_text())
    assert set(saved["self_prompts"]) == {
        role for role, agent in zip(("self-review", "fix-check"), assigned, strict=True) if agent == "self"
    }
    assert saved["review_changes"] == []
    activities = json.loads(inputs[1].read_text())["activities"]
    assert len(activities) == 1 and activities[0]["stage"] == "pre_push_review"
    assert activities[0]["seconds"] is None
    receipt = mod.verifier.read_dispatch(batch.artifact_dir / "fix-check-receipt")
    assert receipt["request"] == inputs[2]
    assert len(receipt["batch"]["results"]) == 1
    if assigned[1] == "self":
        assert receipt["batch"]["state"] == "self" and receipt["verifier"] is None
        with pytest.raises(mod.verifier.AcceptError):
            mod.verifier.accept(batch.artifact_dir / "fix-check-receipt")
    else:
        assert receipt["verifier"]["provenance"]["agent_id"] == assigned[1]
        with pytest.raises(mod.verifier.AcceptError):
            mod.verifier.accept(batch.artifact_dir / "fix-check-receipt")


@pytest.mark.parametrize("wrong", ["pr", "head"])
def test_verified_input_mismatch_never_consumes_the_only_review(inputs: Any, tmp_path: Path, wrong: str) -> None:
    path = Path(inputs[2]["verified_file"])
    value = json.loads(path.read_text())
    if wrong == "pr":
        value["pr"]["number"] += 1
    else:
        value["reviewed_head"] = "f" * 40
    path.write_text(json.dumps(value))
    with pytest.raises((ValueError, mod.findings.FindingsError)):
        launch(inputs, tmp_path, config())
    assert not (tmp_path / "run").exists()
    assert json.loads(inputs[1].read_text())["activities"] == []


def test_second_review_is_refused_even_when_all_assignments_are_self(inputs: Any, tmp_path: Path) -> None:
    launch(inputs, tmp_path, config())
    with pytest.raises(ValueError):
        mod.run(config(), "self-review", inputs[0], tmp_path / "second", planning_file=inputs[1], fix_input=inputs[2])
    assert not (tmp_path / "second").exists()


def test_existing_lock_does_not_start_or_erase_another_call(inputs: Any, tmp_path: Path) -> None:
    lock = inputs[1].with_suffix(".json.review-lock")
    lock.write_text("other-session")
    with pytest.raises(ValueError):
        launch(inputs, tmp_path, config())
    assert lock.read_text() == "other-session"
    assert json.loads(inputs[1].read_text())["activities"] == []


@pytest.mark.usefixtures("parent")
def test_release_stale_lock_never_moves_a_running_helpers_lock(inputs: Any, tmp_path: Path) -> None:
    request, planning, fix_input = inputs
    owner = str(tmp_path / "round")
    stamp = liveness.current_stamp().model_dump()
    pid = os.getppid()
    parent = Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()
    stamp.update(pid=pid, starttime=int(parent[19]))
    lock = planning.with_suffix(".json.review-lock")
    lock.write_text(
        json.dumps(
            {
                "schema": mod.LOCK_SCHEMA,
                "owner_id": owner,
                "process": stamp,
                "pr": request["pr"],
                "source_head": request["source_head"],
                "revision": request["revision"],
                "output_dir": str(tmp_path / "round" / "self-review-1"),
                "created_at": "2026-11-23T00:00:00+00:00",
            }
        )
    )
    before = (lock.read_bytes(), planning.read_bytes())
    adapter = FakeAdapter()
    output = tmp_path / "round" / "self-review-2"
    output.parent.mkdir()
    with pytest.raises(mod.RoleRefusal) as refused:
        mod.run(
            config("a", "b"),
            "self-review",
            request,
            output,
            planning_file=planning,
            fix_input=fix_input,
            owner=owner,
            release_stale_lock=True,
            adapter_loader=adapter,
        )
    assert {(error["location"], error["cause"]) for error in refused.value.errors} == {(str(lock), "lock_active")}
    assert (lock.read_bytes(), planning.read_bytes()) == before
    assert not list(lock.parent.glob(lock.name + ".stale-*"))
    assert not output.exists()
    assert adapter.requests == []


def test_environment_preflight_does_not_launch_or_consume_review(
    inputs: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.agent_runner import workspace
    from tools.agent_runner.workspace import CheckoutAuditError, create_worktree

    monkeypatch.setattr(workspace, "_REMOVAL_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr(workspace, "_REMOVAL_POLL_SECONDS", 0.01)
    request, planning, fix_input = inputs
    root = Path(request["repository"])
    external = create_worktree(root, "HEAD", tmp_path / "旧 checkout\n移動前")
    (external / ".git").write_text(f"gitdir: {tmp_path / 'absent'}\n")
    before = planning.read_bytes()
    adapter = FakeAdapter()
    output = tmp_path / "run"
    with pytest.raises(CheckoutAuditError):
        mod.run(
            config("a", "b"),
            "self-review",
            request,
            output,
            planning_file=planning,
            fix_input=fix_input,
            adapter_loader=adapter,
        )
    assert adapter.requests == []
    assert not output.exists()
    assert planning.read_bytes() == before
    assert not planning.with_suffix(".json.review-lock").exists()


def test_role_projection_keeps_fallback_and_rejects_lost_constraints() -> None:
    selected = config("a", "b")
    selected.workflows["fix"].assignments["implement"].fallback = ["b"]
    projected = mod.project(selected, "implement")
    assert projected.workflows["fix"].assignments["implement"].fallback == ["b"]
    assert set(projected.workflows["fix"].assignments) == {"implement"}
    selected = config("b", "self")
    selected.workflows["fix"].exclude_same_model_as = {"self-review": "implement"}
    with pytest.raises(ConfigError):
        mod.project(selected, "self-review")


def test_invalid_writable_review_role_never_consumes_budget(inputs: Any, tmp_path: Path) -> None:
    selected = config()
    selected.roles["self-review"].writes = True
    with pytest.raises(ConfigError):
        launch(inputs, tmp_path, selected)
    assert json.loads(inputs[1].read_text())["activities"] == []


def test_implement_uses_only_implement_and_does_not_consume_review_budget(inputs: Any, tmp_path: Path) -> None:
    adapter = FakeAdapter()
    batch = mod.run(config(), "implement", inputs[0], tmp_path / "implement", adapter_loader=adapter)
    assert batch.state == "success" and [result.role for result in batch.results] == ["implement"]
    assert json.loads(inputs[1].read_text())["activities"] == []


def fix_worktree(inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path) -> Path:
    """main の HEAD を source_head に戻し、revision を HEAD に持つ修正の worktree を別に作る（PR の作業の形）。"""
    request = inputs[0]
    repo = Path(request["repository"])
    git(repo, "checkout", "-q", "--detach", request["source_head"])
    worktree = tmp_path / "修正の worktree"
    git(repo, "worktree", "add", "-q", "--detach", str(worktree), request["revision"])
    return worktree


def test_repository_whose_head_is_not_revision_is_refused(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path
) -> None:
    """親の main worktree を渡すと、修正を commit する worktree を runner が保護できない（#756）。"""
    request, planning, fix_input = inputs
    worktree = fix_worktree(inputs, tmp_path)
    with pytest.raises(mod.RoleInputError):
        mod.run(config(), "implement", request, tmp_path / "refused", planning_file=planning, fix_input=fix_input)
    assert not (tmp_path / "refused").exists()
    assert json.loads(planning.read_text())["activities"] == []
    request["repository"] = fix_input["repository"] = str(worktree)
    adapter = FakeAdapter()
    batch = mod.run(
        config(),
        "implement",
        request,
        tmp_path / "run",
        planning_file=planning,
        fix_input=fix_input,
        adapter_loader=adapter,
    )
    assert batch.state == "success"


def test_disappeared_registration_outside_the_target_is_refused_by_cli(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """対象でない登録が担当の実行中に消えたら、CLI が outside_changes に報告して 0 以外で終わる（#1099）。"""
    from tools.agent_runner.workspace import create_worktree

    request = inputs[0]
    worktree = fix_worktree(inputs, tmp_path)
    request["repository"] = str(worktree)
    external = create_worktree(worktree, "HEAD", tmp_path / "external")

    class Disappearing(FakeAdapter):
        def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
            shutil.rmtree(external)
            return super().collect(context, stdout_path, stderr_path)

    original_run = mod.run

    def run_with_disappearing(*args: Any, **kwargs: Any) -> Any:
        return original_run(*args, adapter_loader=Disappearing(), **kwargs)

    def load_fixture_config(*args: Any, **kwargs: Any) -> Config:
        return config()

    monkeypatch.setattr(mod, "load_config", load_fixture_config)
    monkeypatch.setattr(mod, "run", run_with_disappearing)
    request_file = tmp_path / "request.json"
    request_file.write_text(json.dumps(request))
    status = mod.main(
        ["--phase", "implement", "--request", str(request_file), "--output-dir", str(tmp_path / "implement")]
    )
    reported = json.loads(capsys.readouterr().out)
    assert reported["state"] == "success"
    assert reported["outside_changes"] == [str(external)]
    assert status != 0


# codex は read-only の sandbox で helper を起動できない（#731）
def test_review_assignment_that_cannot_run_the_helpers_stops_before_reserving_the_review(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path, parent: Path
) -> None:
    """完了できない担当は、1 回枠を消費する前に止める（#731）。fallback は一次担当が self でも見る。"""
    selected = config()
    selected.workflows["fix"].assignments["fix-check"].fallback = ["c"]
    adapter = FakeAdapter()
    with pytest.raises(mod.RoleInputError):
        launch(inputs, tmp_path, selected, adapter_loader=adapter)
    assert adapter.requests == []
    assert json.loads(inputs[1].read_text())["activities"] == []
    assert not (tmp_path / "run").exists()
    assert not inputs[1].with_suffix(".json.review-lock").exists()


def test_prepare_unsupported_fallback_stops_before_reserving_the_review(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """prepare 非対応の fallback は、一次担当が self でも起動・1 回枠の予約の前に止める。

    prepare 対応集合を狭めて非対応の担当を作る（現在の runtime 一覧は写さない）。
    """
    monkeypatch.setattr(
        mod.review_entry, "PREPARE_RUNTIMES", tuple(r for r in mod.review_entry.PREPARE_RUNTIMES if r != "pi")
    )
    selected = config()
    selected.workflows["fix"].assignments["self-review"].fallback = ["b"]
    adapter = FakeAdapter()
    with pytest.raises(mod.RoleInputError):
        launch(inputs, tmp_path, selected, adapter_loader=adapter)
    assert adapter.requests == []
    assert json.loads(inputs[1].read_text())["activities"] == []
    assert not (tmp_path / "run").exists()
    assert not inputs[1].with_suffix(".json.review-lock").exists()


def test_controller_without_self_review_stops_before_reserving_the_review(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """self が自己レビューを実行する構成で、司令塔が未対応なら 1 回枠を予約しない。"""
    request, planning, fix_input = inputs
    request_file = tmp_path / "request.json"
    request_file.write_text(json.dumps(request), encoding="utf-8")
    fix_input_file = tmp_path / "fix-input.json"
    fix_input_file.write_text(json.dumps(fix_input), encoding="utf-8")
    before = planning.read_bytes()

    def fixture_config(*args: Any, **kwargs: Any) -> Config:
        return config()

    monkeypatch.setattr(mod, "load_config", fixture_config)
    entry = mod.controllers.CONTROLLER_RUNTIMES["agy"]
    monkeypatch.setitem(mod.controllers.CONTROLLER_RUNTIMES, "agy", entry._replace(self_review=False))
    arguments = [
        "--phase",
        "self-review",
        "--request",
        str(request_file),
        "--output-dir",
        str(tmp_path / "run"),
        "--planning-file",
        str(planning),
        "--fix-input",
        str(fix_input_file),
        "--owner",
        str(tmp_path / "round"),
        "--controller-runtime",
        "agy",
    ]

    code = mod.main(arguments)

    reservation = planning.with_name(planning.name + ".reservation")
    assert code == 2
    assert not reservation.exists()
    assert planning.read_bytes() == before

    monkeypatch.setitem(mod.controllers.CONTROLLER_RUNTIMES, "agy", entry._replace(self_review=True))
    mod.main(arguments)
    assert reservation.is_file()
    assert len(json.loads(planning.read_text())["activities"]) == 1


def test_output_below_file_does_not_consume_the_review_reservation(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    request, planning, fix_input = inputs
    request_file = tmp_path / "request.json"
    request_file.write_text(json.dumps(request), encoding="utf-8")
    fix_input_file = tmp_path / "fix-input.json"
    fix_input_file.write_text(json.dumps(fix_input), encoding="utf-8")
    before = planning.read_bytes()

    code = mod.main(
        [
            "--phase",
            "self-review",
            "--request",
            str(request_file),
            "--output-dir",
            str(request_file / "run"),
            "--planning-file",
            str(planning),
            "--fix-input",
            str(fix_input_file),
            "--owner",
            str(tmp_path / "round"),
            "--controller-runtime",
            "agy",
        ]
    )

    assert planning.read_bytes() == before
    assert not planning.with_name(planning.name + ".reservation").exists()
    assert code == 2
    reported = json.loads(capsys.readouterr().out)
    assert not reported["launched"]


def test_planning_inside_fix_check_review_dir_stops_before_reserving(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path
) -> None:
    """#891 の構成（planning が fix-check の review_dir の中）は、1 回枠の予約の前に止まる。"""
    request, planning, fix_input = inputs
    verified = Path(fix_input["review_dir"]) / "verified"
    verified.mkdir()
    inside = verified / planning.name
    planning.rename(inside)
    with pytest.raises(mod.RoleInputError):
        launch((request, inside, fix_input), tmp_path, config(), adapter_loader=FakeAdapter())
    assert json.loads(inside.read_text())["activities"] == []
    assert not (tmp_path / "run").exists()


def restaged_inputs(inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path) -> dict[str, Any]:
    """復旧の入力。review_dir を別の新しい staging にし、verified_file もそこへ写す。"""
    fix_input = inputs[2]
    staging = tmp_path / "recovery-staging"
    staging.mkdir()
    verified = staging / Path(fix_input["verified_file"]).name
    shutil.copyfile(fix_input["verified_file"], verified)
    return dict(fix_input, review_dir=str(staging), verified_file=str(verified))


@pytest.fixture
def previous_helper_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    def stopped(_: object) -> str:
        return "stopped"

    monkeypatch.setattr(mod, "_helper_stopped", stopped)


@pytest.mark.usefixtures("previous_helper_stopped")
def test_recover_from_unperformed_reservation_runs_once(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """予約の後・起動の前に失敗した run は、正しい staging なら 1 回だけ復旧できる（無限の再試行にしない）。"""
    request, planning, _ = inputs
    first_output = tmp_path / "run"
    owner = str(tmp_path)
    original = mod.run_workflow

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RunnerError("output_io")

    monkeypatch.setattr(mod, "run_workflow", broken)
    with pytest.raises(RunnerError):
        launch(inputs, tmp_path, config(), owner=owner, adapter_loader=FakeAdapter())
    activities = json.loads(planning.read_text())["activities"]
    assert len(activities) == 1 and activities[0]["stage"] == "pre_push_review"
    assert planning.with_name(planning.name + ".reservation").is_file()
    monkeypatch.setattr(mod, "run_workflow", original)
    recovered_input = restaged_inputs(inputs, tmp_path)
    batch = mod.run(
        config(),
        "self-review",
        request,
        tmp_path / "recovered",
        planning_file=planning,
        fix_input=recovered_input,
        recover_from=first_output,
        owner=owner,
        adapter_loader=FakeAdapter(),
    )
    activities = json.loads(planning.read_text())["activities"]
    assert len(activities) == 1 and activities[0]["stage"] == "pre_push_review"
    recovery = planning.with_name(planning.name + ".recovery")
    record = json.loads(recovery.read_text())
    assert record["previous"]["output_dir"] == str(first_output)
    saved = json.loads((batch.artifact_dir / "roles.json").read_text())
    assert saved["recovery"] == str(recovery)
    with pytest.raises(mod.RoleInputError):
        mod.run(
            config(),
            "self-review",
            request,
            tmp_path / "third",
            planning_file=planning,
            fix_input=recovered_input,
            recover_from=first_output,
            owner=owner,
            adapter_loader=FakeAdapter(),
        )
    assert not (tmp_path / "third").exists()


@pytest.mark.usefixtures("previous_helper_stopped")
def test_recover_from_rejects_a_run_that_launched_a_reviewer(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path, parent: Path
) -> None:
    """試行のディレクトリがある（レビューが実施された可能性がある）run は未実施と判断しない。"""
    request, planning, _ = inputs
    first_output = tmp_path / "run"
    owner = str(tmp_path)
    launch(inputs, tmp_path, config("a", "self"), owner=owner, adapter_loader=FakeAdapter())
    assert any(first_output.glob("*/attempt-*"))
    with pytest.raises(mod.RoleInputError):
        mod.run(
            config("a", "self"),
            "self-review",
            request,
            tmp_path / "recovered",
            planning_file=planning,
            fix_input=restaged_inputs(inputs, tmp_path),
            recover_from=first_output,
            owner=owner,
            adapter_loader=FakeAdapter(),
        )
    assert not planning.with_name(planning.name + ".recovery").exists()


@pytest.mark.usefixtures("previous_helper_stopped")
def test_recover_from_does_not_relaunch_when_attempts_show_a_launch(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path, parent: Path
) -> None:
    """記録が準備だけの失敗でも、試行のディレクトリに起動の形跡があれば復旧せず、担当を二重に起動しない。"""
    request, planning, _ = inputs
    first_output = tmp_path / "run"
    owner = str(tmp_path)
    launch(inputs, tmp_path, config("a", "self"), owner=owner, adapter_loader=FakeAdapter())
    roles_path = first_output / "roles.json"
    roles = json.loads(roles_path.read_text())
    for result in roles["batch"]["results"]:
        for attempt in result["attempts"]:
            attempt.update(
                state="launch_failed",
                stop_confirmed=True,
                preparation_diagnostic={"stage": "worktree", "reason": "unknown"},
            )
    roles_path.write_text(json.dumps(roles))
    assert any(path.name == "request.json" for path in first_output.glob("*/attempt-*/*"))

    with pytest.raises(mod.RoleInputError):
        mod.run(
            config("a", "self"),
            "self-review",
            request,
            tmp_path / "recovered",
            planning_file=planning,
            fix_input=restaged_inputs(inputs, tmp_path),
            recover_from=first_output,
            owner=owner,
            adapter_loader=FakeAdapter(),
        )
    assert not planning.with_name(planning.name + ".recovery").exists()
    assert not (tmp_path / "recovered").exists()


def test_review_directory_tampering_is_not_accepted_or_cleaned(inputs: Any, tmp_path: Path) -> None:
    class Tampering(FakeAdapter):
        def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
            Path(inputs[2]["review_dir"], "external-change").write_text("do not erase")
            return super().collect(context, stdout_path, stderr_path)

    batch = launch(inputs, tmp_path, config("a", "b"), adapter_loader=Tampering())
    saved = json.loads((batch.artifact_dir / "roles.json").read_text())
    assert saved["review_changes"] == ["external-change"]
    with pytest.raises(mod.verifier.AcceptError):
        mod.verifier.accept(batch.artifact_dir / "fix-check-receipt")
    assert Path(inputs[2]["review_dir"], "external-change").read_text() == "do not erase"


# --- 外部 self-review の照合 ----------------------------------------------------------------------------------------

# pr-review の complete と同じ形の payload と成果 2 件を作る。agy の identity は実 adapter が stream から観測する。
SELF_REVIEW_PROGRAM = r"""
import hashlib, json, pathlib, sys
request_bytes = (pathlib.Path.cwd().parent / "request.json").read_bytes()
request = json.loads(request_bytes)
scenario = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
message = json.load(sys.stdin)
with pathlib.Path(str(sys.argv[1]) + ".launches").open("a", encoding="utf-8") as launches_file:
    launches_file.write("launch\n")
# 出し直し: 成果を保存し直さず、依頼文の helper を実行して標準出力をそのまま最終応答にする
if scenario.get("reemit") and scenario["document"]["reviewer"]["runtime"] == "agy":
    import shlex, subprocess
    conversation = scenario["conversation_id"] + "-reemit"
    model = scenario["document"]["reviewer"]["model"]
    def emit_reemit(event):
        print(json.dumps(event, ensure_ascii=False))
        sys.stdout.flush()
    emit_reemit({"event": "init", "conversation_id": conversation, "init": {"model": model}})
    emit_reemit({"event": "step_update", "step_update": {
        "conversation_id": conversation, "step_index": 0, "state": "DONE", "step_type": "user_input"}})
    emit_reemit({"event": "step_update", "step_update": {
        "conversation_id": conversation, "step_index": 1, "state": "DONE", "step_type": "agent_response",
        "text_delta": "reemit report"}})
    prompt = message["message"]["content"]
    command_line = next(line for line in prompt.splitlines() if "reemit-report" in line)
    tokens = shlex.split(command_line)
    script = next(token for token in tokens if token.endswith("run_roles.py"))
    record_path = tokens[tokens.index("--record") + 1]
    completed = subprocess.run(
        [sys.executable, script, "reemit-report", "--record", record_path,
         "--work-dir", str(pathlib.Path.cwd())],
        capture_output=True, text=True, check=False)
    emit_reemit({"event": "result", "result": {
        "conversation_id": conversation, "status": "SUCCESS",
        "response": completed.stdout.strip(), "num_turns": 1}})
    sys.exit(completed.returncode)
document = scenario["document"]
document["reviewer"]["provenance"].update({key: request[key] for key in ("run_id", "request_id", "agent_id", "role")})
review_dir = pathlib.Path(scenario["review_dir"])
review = review_dir / document["reviewer"]["review_file"]
candidates = review_dir / "findings" / (review.stem + "-" + scenario["revision"][:12] + ".json")
candidates.parent.mkdir(parents=True, exist_ok=True)
review.write_text(scenario["markdown"], encoding="utf-8")
candidates.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
# pr-review helper と同じく、保存成果を指す実行記録を残す（runner 欄は caller が追記する）
import importlib.util
spec = importlib.util.spec_from_file_location(
    "self_review_run_record",
    pathlib.Path(scenario["tool_root"]) / ".agents/skills/pr-review/scripts/review_run_record.py")
record = importlib.util.module_from_spec(spec)
spec.loader.exec_module(record)
parent = pathlib.Path(scenario["parent"])
target = {"repository": scenario["repository"], "number": scenario["number"],
          "head_ref": "self-review", "head_sha": scenario["source_head"]}
reviewer_record = {key: document["reviewer"][key] for key in ("model", "runtime", "provenance")}
record_path = review_dir / "runs" / f"20261008T150000Z-{document['reviewer']['model']}-abcd1234.json"
record.create(parent, record_path, record.started_document(
    target=target, review_kind="commit", reviewed_head=scenario["revision"],
    reviewer=reviewer_record, started_at=document["timing"]["started_at"]))
record.update(parent, record_path, record.mark_prepared(
    mode="Initial", base=scenario["source_head"],
    inputs={"request": {"sha256": hashlib.sha256(request_bytes).hexdigest(), "deadline_seconds": 60},
            "previous_review": None,
            "records": {"sha256": "0" * 64, "decisions": {}},
            "diff": {"files": 0, "added": 0, "deleted": 0, "binary": 0}},
    prepare_seconds=0.1))
outputs = record.outputs_document(review_path=review, findings_path=candidates, document=document)
finished = {"finished_at": document["timing"]["finished_at"],
            "seconds": {key: 0.1 for key in ("review_seconds", "save_seconds", "cleanup_seconds", "total_seconds")}}
if scenario.get("cleanup_failed"):
    record.update(parent, record_path, record.mark_failed("cleanup", "fixture", outputs=outputs, **finished))
else:
    record.update(parent, record_path, record.mark_success(outputs, **finished))
payload = {key: request[key] for key in ("run_id", "request_id", "agent_id", "role")}
payload.update(schema_version=1, status="success", repository=scenario["repository"], pr_number=scenario["number"],
               pr_head=scenario["source_head"], reviewed_head=scenario["revision"],
               review_file=str(review), findings_file=str(candidates), active_findings=0,
               cleanup="success", cleanup_details={}, retained_paths=None, reason=None,
               reviewer=document["reviewer"], timing=document["timing"])
if document["reviewer"]["runtime"] == "pi":
    assert message == request
    if scenario.get("omit_payload"):
        sys.exit(0)
    if scenario.get("omit_status"):
        del payload["status"]
        del payload["reason"]
    receipt = {key: request[key] for key in ("schema_version", "run_id", "request_id", "agent_id", "role")}
    receipt.update(status="success", payload=payload)
    pathlib.Path(sys.argv[2]).write_text(json.dumps(receipt), encoding="utf-8")
    sys.exit(0)

assert message["event"] == "user"
conversation = scenario["conversation_id"]
model = document["reviewer"]["model"]

def emit(event):
    print(json.dumps(event, ensure_ascii=False))
    sys.stdout.flush()

emit({"event": "init", "conversation_id": conversation, "init": {"model": model}})
emit({"event": "step_update", "step_update": {
    "conversation_id": conversation, "step_index": 0, "state": "DONE", "step_type": "user_input"}})
emit({"event": "step_update", "step_update": {
    "conversation_id": conversation, "step_index": 1, "state": "DONE", "step_type": "agent_response",
    "text_delta": "review done"}})
# 成果を保存した後、最終 payload を出さずに終了する（runner が payload を持たない失敗の再現）
if scenario.get("crash_after_save"):
    sys.exit(scenario.get("exit_code", 3))
emit({"event": "result", "result": {
    "conversation_id": conversation, "status": "SUCCESS", "response": json.dumps(payload, ensure_ascii=False),
    "num_turns": 1}})
# Non-zero exit after saving artifacts and payload (runner keeps payload but records response_failed)
sys.exit(scenario.get("exit_code", 0))
"""


def agy_self_review_setup(
    tmp_path: Path, parent: Path, *, session_id: str, fallback: list[str] | None = None
) -> tuple[dict[str, Any], Path, dict[str, Any], Config, Path]:
    """source_head と未 push の revision が異なる入力と、agy の外部 self-review 担当の設定を作る。"""
    tmp_path.mkdir(parents=True, exist_ok=True)
    request, planning, fix_input = make_inputs(tmp_path)
    revision = request["revision"]
    model = "agy-review-model"
    stem = f"{model}-commit-{revision}"
    review_dir = parent / "reviews" / "usaturn" / "maatlog-poc" / f"#900-{tmp_path.name}"
    document: dict[str, Any] = {
        "schema": "review-findings/v2",
        "kind": "candidates",
        "source": "reviewer",
        "pr": request["pr"],
        "reviewed_head": revision,
        "base": request["source_head"],
        "reviewer": {
            "model": model,
            "runtime": "agy",
            "review_file": f"{stem}.md",
            "provenance": {
                "agent_id": "reviewer",
                "role": "self-review",
                "provider": "unknown",
                "effort": "unknown",
                "session_id": session_id,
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
        "findings": [],
        "unverified_candidates": [],
    }
    markdown = (
        f"- 対象: PR #900 / head {revision[:12]} / 2026-10-08\n"
        f"- レビュアー: {model}（ランタイム: agy）\n\n"
        "## Review history\n\n| Reviewed at (UTC) | HEAD | Mode |\n|---|---|---|\n"
        f"| 2026-10-08T15:00:00Z | `{revision[:12]}` | Initial |\n\n"
        "## Summary\n\n全体差分を確認した。\n"
    )
    scenario = tmp_path / "agy-self-review.json"
    scenario.write_text(
        json.dumps(
            {
                "repository": request["pr"]["repository"],
                "number": request["pr"]["number"],
                "source_head": request["source_head"],
                "revision": revision,
                "review_dir": str(review_dir),
                "parent": str(parent),
                "tool_root": str(mod.ROOT),
                "conversation_id": "conversation-self-review",
                "document": document,
                "markdown": markdown,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    program = tmp_path / "agy_self_review.py"
    program.write_text(SELF_REVIEW_PROGRAM, encoding="utf-8")
    selected = Config(
        agents={
            "a": Agent(runtime="pi", command=[sys.executable, "-c", PROGRAM], model="a"),
            "reviewer": Agent(runtime="agy", command=[sys.executable, str(program), str(scenario)], model=model),
        },
        roles={
            name: Role(writes=name == "implement", deadline_seconds=60.0, result_shape="json")
            for name in ("implement", "self-review", "fix-check")
        },
        workflows={
            "fix": Workflow(
                assignments={
                    "implement": Assignment(agents=["a"]),
                    "self-review": Assignment(agents=["reviewer"], fallback=list(fallback) if fallback else []),
                    "fix-check": Assignment(agents=["self"]),
                }
            )
        },
    )
    return request, planning, fix_input, selected, scenario


def pi_self_review_scenario(selected: Config, template: Path, **options: bool) -> Path:
    """同じ PR の別ディレクトリに、pi が独立した成果と実行記録を残す。"""
    scenario = json.loads(template.read_text(encoding="utf-8"))
    directory = Path(scenario["review_dir"])
    scenario["review_dir"] = str(directory.with_name(directory.name + "-pi"))
    reviewer = scenario["document"]["reviewer"]
    reviewer.update(model="a", runtime="pi", review_file=f"a-commit-{scenario['revision']}.md")
    reviewer["provenance"]["session_id"] = "fake-session"
    scenario["markdown"] = scenario["markdown"].replace("agy-review-model（ランタイム: agy）", "a（ランタイム: pi）")
    scenario.update(options)
    path = template.with_name("pi-self-review.json")
    path.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    selected.agents["a"].command = [*selected.agents["reviewer"].command[:-1], str(path)]
    return path


def self_review_adapter(runtime: str) -> Adapter:
    from tools.agent_runner.adapters import load_adapter

    return load_adapter("agy") if runtime == "agy" else FakeAdapter()


def test_external_agy_self_review_is_accepted_when_identity_matches(
    tmp_path: Path, parent: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """未 push revision のレビューで、観測と成果が一致すれば caller は受け入れる（prepare→complete→caller）。"""
    from tools.agent_runner.adapters import load_adapter

    request, planning, fix_input, selected, _ = agy_self_review_setup(
        tmp_path / "run-check", parent, session_id="conversation-self-review"
    )
    batch = mod.run(
        selected,
        "self-review",
        request,
        tmp_path / "run",
        planning_file=planning,
        fix_input=fix_input,
        adapter_loader=load_adapter,
    )
    assert batch.state == "success"
    saved = json.loads((batch.artifact_dir / "roles.json").read_text())
    assert saved["review_identity"] == []
    reviewer = next(item for item in batch.results if item.role == "self-review")
    assert reviewer.state == "success" and reviewer.actual_agent == "reviewer"
    assert reviewer.attempts[-1].identity.session_id == "conversation-self-review"

    # 同じ attempt の runner 観測が実行記録に追記され、受理した成果は再利用の照合も通る
    assert saved["runner_attachment"]["status"] == "success"
    scenario_values = json.loads((tmp_path / "run-check" / "agy-self-review.json").read_text())
    records = sorted((Path(scenario_values["review_dir"]) / "runs").glob("*.json"))
    assert len(records) == 1
    runner = json.loads(records[0].read_text())["runner"]
    assert runner is not None
    attempt = reviewer.attempts[-1]
    assert runner["identity"]["model"] == attempt.identity.model
    assert runner["identity"]["session_id"] == attempt.identity.session_id
    assert runner["attempt"]["state"] == "success"
    assert runner["attempt"]["exit_code"] == 0
    assert runner["attempt"]["stop_confirmed"] is True
    payload = cast(dict[str, Any], attempt.payload)
    mod.review_identity.validate_reusable(
        json.loads(Path(payload["findings_file"]).read_text()),
        findings_path=Path(payload["findings_file"]),
        review_path=Path(payload["review_file"]),
        review_dir=Path(payload["review_file"]).parent,
        config=selected,
    )

    # CLI の終了判定も同じ照合を通る（予約は 1 回だけなので、別の入力で実行する）
    request, planning, fix_input, selected, _ = agy_self_review_setup(
        tmp_path / "cli-check", parent, session_id="conversation-self-review"
    )
    request_file = tmp_path / "request.json"
    request_file.write_text(json.dumps(request), encoding="utf-8")
    fix_input_file = tmp_path / "fix-input.json"
    fix_input_file.write_text(json.dumps(fix_input), encoding="utf-8")

    def fixture_config(*args: Any, **kwargs: Any) -> Config:
        return selected

    monkeypatch.setattr(mod, "load_config", fixture_config)
    status = mod.main(
        [
            "--phase",
            "self-review",
            "--request",
            str(request_file),
            "--output-dir",
            str(tmp_path / "cli-run"),
            "--planning-file",
            str(planning),
            "--fix-input",
            str(fix_input_file),
        ]
    )
    assert status == 0


def test_external_agy_self_review_with_mismatched_session_fails_batch_and_exit(
    tmp_path: Path, parent: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """runner が success でも session の不一致は受け入れず、返却 batch・roles.json・終了判定が失敗になる。"""
    from tools.agent_runner.adapters import load_adapter

    request, planning, fix_input, selected, _ = agy_self_review_setup(
        tmp_path / "run-check", parent, session_id="another-attempt-session"
    )
    batch = mod.run(
        selected,
        "self-review",
        request,
        tmp_path / "run",
        planning_file=planning,
        fix_input=fix_input,
        adapter_loader=load_adapter,
    )
    assert batch.state != "success"
    reviewer = next(item for item in batch.results if item.role == "self-review")
    assert reviewer.state == "invalid_result"
    # 観測（attempts）は残し、成功を偽らない
    assert reviewer.attempts[-1].identity.session_id == "conversation-self-review"
    saved = json.loads((batch.artifact_dir / "roles.json").read_text())
    assert saved["batch"]["state"] == batch.state
    assert saved["review_identity"] and saved["review_identity"][0]["reason"]
    payload = cast(dict[str, Any], reviewer.attempts[-1].payload)
    candidates = Path(str(payload["findings_file"]))
    before = candidates.read_bytes()

    request, planning, fix_input, selected, _ = agy_self_review_setup(
        tmp_path / "cli-check", parent, session_id="another-attempt-session"
    )
    request_file = tmp_path / "request.json"
    request_file.write_text(json.dumps(request), encoding="utf-8")
    fix_input_file = tmp_path / "fix-input.json"
    fix_input_file.write_text(json.dumps(fix_input), encoding="utf-8")

    def fixture_config(*args: Any, **kwargs: Any) -> Config:
        return selected

    monkeypatch.setattr(mod, "load_config", fixture_config)
    status = mod.main(
        [
            "--phase",
            "self-review",
            "--request",
            str(request_file),
            "--output-dir",
            str(tmp_path / "cli-run"),
            "--planning-file",
            str(planning),
            "--fix-input",
            str(fix_input_file),
        ]
    )
    assert status != 0
    reported = json.loads(capsys.readouterr().out)
    assert reported["state"] != "success"
    # 保存済み成果は書き換えない
    assert candidates.read_bytes() == before
    # 却下した成果には runner 観測を追記しない（再利用の根拠を与えない）
    scenario_values = json.loads((tmp_path / "run-check" / "agy-self-review.json").read_text())
    records = sorted((Path(scenario_values["review_dir"]) / "runs").glob("*.json"))
    assert len(records) == 1
    assert json.loads(records[0].read_text())["runner"] is None


def test_external_agy_self_review_fallback_does_not_hide_failed_agy_artifacts(tmp_path: Path, parent: Path) -> None:
    """fallback が成功しても、先行する失敗 agy が成果を残したら外部 self-review は受け入れない。

    実担当の runtime が agy でないため先行 agy attempt の成果が照合をすり抜ける残存経路の再現。
    必須照合の失敗は返却 batch の状態に反映し、成果は書き換えず、runner 観測も追記しない。
    """
    request, planning, fix_input, selected, scenario_path = agy_self_review_setup(
        tmp_path / "run-check", parent, session_id="conversation-self-review", fallback=["a"]
    )
    pi_self_review_scenario(selected, scenario_path)
    scenario = json.loads(scenario_path.read_text(encoding="utf-8"))
    scenario["exit_code"] = 3
    scenario_path.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")

    batch = mod.run(
        selected,
        "self-review",
        request,
        tmp_path / "run",
        planning_file=planning,
        fix_input=fix_input,
        adapter_loader=self_review_adapter,
    )

    assert batch.state != "success"
    reviewer = next(item for item in batch.results if item.role == "self-review")
    assert reviewer.state == "invalid_result" and reviewer.actual_agent == "a"
    assert reviewer.attempts[-1].state == "success"
    # fallback の成功と先行 agy の失敗（成果保存後の非0終了）が記録されている
    assert [attempt.agent_id for attempt in reviewer.attempts] == ["reviewer", "a"]
    assert reviewer.attempts[0].exit_code != 0 and reviewer.attempts[0].payload is not None
    saved = json.loads((batch.artifact_dir / "roles.json").read_text(encoding="utf-8"))
    assert saved["batch"]["state"] == batch.state
    assert saved["review_identity"] and saved["review_identity"][0]["reason"]
    # 失敗した agy が残した成果は書き換えない
    payload = cast(dict[str, Any], reviewer.attempts[0].payload)
    candidates = Path(str(payload["findings_file"]))
    review = Path(str(payload["review_file"]))
    before = candidates.read_bytes(), review.read_bytes()
    assert candidates.exists() and review.exists()
    # 却下した成果には runner 観測を追記しない（再利用の根拠を与えない）
    records = sorted((Path(scenario["review_dir"]) / "runs").glob("*.json"))
    assert len(records) == 1
    assert json.loads(records[0].read_text())["runner"] is None
    assert (candidates.read_bytes(), review.read_bytes()) == before


def test_external_agy_self_review_fallback_catches_artifacts_without_payload(tmp_path: Path, parent: Path) -> None:
    """agy が成果保存後に payload を出さず終了しても、fallback 成功なら未照合成果で受け入れない。

    payload の欠落だけを根拠に成果なしと扱わないことの外部 self-review 版。成果は書き換えず、runner 観測も追記しない。
    """
    request, planning, fix_input, selected, scenario_path = agy_self_review_setup(
        tmp_path / "run-check", parent, session_id="conversation-self-review", fallback=["a"]
    )
    pi_self_review_scenario(selected, scenario_path)
    scenario = json.loads(scenario_path.read_text(encoding="utf-8"))
    scenario["crash_after_save"] = True
    scenario_path.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")

    batch = mod.run(
        selected,
        "self-review",
        request,
        tmp_path / "run",
        planning_file=planning,
        fix_input=fix_input,
        adapter_loader=self_review_adapter,
    )

    assert batch.state != "success"
    reviewer = next(item for item in batch.results if item.role == "self-review")
    assert reviewer.state == "invalid_result" and reviewer.actual_agent == "a"
    assert reviewer.attempts[-1].state == "success"
    assert [attempt.agent_id for attempt in reviewer.attempts] == ["reviewer", "a"]
    # 先行 agy は成果を保存したが payload を出さずに終了している
    assert reviewer.attempts[0].payload is None
    assert reviewer.attempts[0].exit_code != 0
    saved = json.loads((batch.artifact_dir / "roles.json").read_text(encoding="utf-8"))
    assert saved["batch"]["state"] == batch.state
    assert saved["review_identity"] and saved["review_identity"][0]["reason"]
    # payload が無くても成果は保存済み。書き換えない
    review_dir = Path(scenario["review_dir"])
    review = review_dir / scenario["document"]["reviewer"]["review_file"]
    candidates = review_dir / "findings" / (review.stem + "-" + scenario["revision"][:12] + ".json")
    assert candidates.exists() and review.exists()
    before = candidates.read_bytes(), review.read_bytes()
    # 却下した成果には runner 観測を追記しない（再利用の根拠を与えない）
    records = sorted((review_dir / "runs").glob("*.json"))
    assert len(records) == 1
    assert json.loads(records[0].read_text())["runner"] is None
    assert (candidates.read_bytes(), review.read_bytes()) == before


def test_external_self_review_failure_is_not_recovered_or_handed_to_self(
    tmp_path: Path, parent: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """成果を保存したが後片付けに失敗し、JSON を返さなかった外部 self-review を受け付けない。"""
    request, planning, fix_input, selected, template = agy_self_review_setup(
        tmp_path / "run-check", parent, session_id="conversation-self-review"
    )
    scenario = pi_self_review_scenario(selected, template, cleanup_failed=True, omit_payload=True)
    selected.workflows["fix"].assignments["self-review"] = Assignment(agents=["a"])
    review_dir = Path(json.loads(scenario.read_text())["review_dir"])
    directory = review_dir / "verified"
    directory.mkdir(parents=True, exist_ok=True)
    planning = planning.rename(directory / planning.name)
    original = mod.run

    def run_with_fake(*args: Any, **kwargs: Any) -> Any:
        return original(*args, adapter_loader=self_review_adapter, **kwargs)

    def fixture_config(*args: Any, **kwargs: Any) -> Config:
        return selected

    monkeypatch.setattr(mod, "run", run_with_fake)
    monkeypatch.setattr(mod, "load_config", fixture_config)
    request_file, fix_input_file = tmp_path / "request.json", tmp_path / "fix-input.json"
    request_file.write_text(json.dumps(request))
    fix_input_file.write_text(json.dumps(fix_input))
    output = tmp_path / "run"
    exit_code = mod.main(
        [
            "--phase",
            "self-review",
            "--request",
            str(request_file),
            "--output-dir",
            str(output),
            "--planning-file",
            str(planning),
            "--fix-input",
            str(fix_input_file),
        ]
    )
    assert exit_code == 1
    saved = json.loads((output / "roles.json").read_text())
    result = next(item for item in saved["batch"]["results"] if item["role"] == "self-review")
    attempt = result["attempts"][-1]
    assert attempt["state"] == "response_failed" and attempt["exit_code"] == 0 and attempt["payload"] is None
    (record_path,) = (review_dir / "runs").glob("*.json")
    assert json.loads(record_path.read_text())["failed_at"] == "cleanup"
    entry = next(item for item in saved["self_review"] if item["request_id"] == result["request_id"])
    assert result["state"] == attempt["state"]
    assert entry["verdict"] == "rejected" and entry["recovered"] is None
    assert "self-review" not in saved["self_prompts"]
    assert "self-review" not in json.loads(capsys.readouterr().out)["pending_self"]


def test_supplement_does_not_accept_when_a_failed_attempt_left_unvalidated_artifacts(
    tmp_path: Path, parent: Path
) -> None:
    """補える fallback の payload があっても、先行試行の未照合の成果が残っていれば拒否する。"""
    request, planning, fix_input, selected, template = agy_self_review_setup(
        tmp_path / "run-check", parent, session_id="conversation-self-review", fallback=["a"]
    )
    pi_self_review_scenario(selected, template, omit_status=True)
    scenario = json.loads(template.read_text(encoding="utf-8"))
    scenario["crash_after_save"] = True
    template.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    batch: BatchResult = launch((request, planning, fix_input), tmp_path, selected, adapter_loader=self_review_adapter)
    result = next(item for item in batch.results if item.role == "self-review")
    failed, fallback = result.attempts
    assert failed.payload is None and failed.state != "success"
    assert fallback.state == "success" and isinstance(fallback.payload, dict) and "status" not in fallback.payload
    saved = json.loads((batch.artifact_dir / "roles.json").read_text())
    entry = next(item for item in saved["self_review"] if item["request_id"] == result.request_id)
    assert result.state == "invalid_result"
    assert entry["verdict"] == "rejected"
    # status を補えたうえで、未照合の成果だけが拒否理由になっていることを確かめる。
    assert any(item["field"] == "status" for item in entry["supplementable"])
    assert {item["field"] for item in entry["problems"]} == {"preserved"}
    document = scenario["document"]
    review_dir = Path(scenario["review_dir"])
    review = review_dir / document["reviewer"]["review_file"]
    candidates = review_dir / "findings" / f"{review.stem}-{scenario['revision'][:12]}.json"
    assert {Path(path) for path in entry["preserved"]} >= {review, candidates}
    document["reviewer"]["provenance"].update(
        run_id=batch.run_id,
        request_id=result.request_id,
        agent_id=failed.agent_id,
        role=result.role,
    )
    assert review.read_bytes() == scenario["markdown"].encode()
    assert candidates.read_bytes() == json.dumps(document, ensure_ascii=False).encode()


def launches(scenario: Path) -> int:
    """fake の担当が起動するたびに scenario の隣へ 1 行追記される起動記録の行数。"""
    path = scenario.with_name(scenario.name + ".launches")
    return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0


def test_reemitted_report_launches_the_reviewer_once_and_keeps_one_reservation(tmp_path: Path, parent: Path) -> None:
    """保存後に最終応答を失った自己レビューは、報告の出し直しで 1 回だけ担当を起動し、予約を 1 件に保つ。"""
    request, planning, fix_input, selected, scenario = agy_self_review_setup(
        tmp_path, parent, session_id="conversation-self-review"
    )
    # payload を失った試行の保存先を _self_review_directory が planning から辿れるよう、
    # planning を review_dir の verified に置く
    review_dir = Path(json.loads(scenario.read_text(encoding="utf-8"))["review_dir"])
    verified = review_dir / "verified"
    verified.mkdir(parents=True, exist_ok=True)
    planning = planning.rename(verified / planning.name)
    (tmp_path / "round").mkdir()
    options = json.loads(scenario.read_text(encoding="utf-8"))
    options["crash_after_save"] = True
    options["exit_code"] = 0
    scenario.write_text(json.dumps(options, ensure_ascii=False), encoding="utf-8")
    first = tmp_path / "round" / "self-review-1"
    batch = mod.run(
        selected,
        "self-review",
        request,
        first,
        planning_file=planning,
        fix_input=fix_input,
        owner=str(tmp_path / "round"),
        adapter_loader=self_review_adapter,
    )
    roles = json.loads((batch.artifact_dir / "roles.json").read_text(encoding="utf-8"))
    assert [entry["verdict"] for entry in roles["self_review"]] == ["rejected"]

    options["crash_after_save"] = False
    options["reemit"] = True
    scenario.write_text(json.dumps(options, ensure_ascii=False), encoding="utf-8")
    second = tmp_path / "round" / "self-review-2"
    reemitted = mod.reemit_report(
        selected,
        request,
        second,
        planning_file=planning,
        previous=first,
        owner=str(tmp_path / "round"),
        adapter_loader=self_review_adapter,
    )
    saved = json.loads((reemitted.artifact_dir / "roles.json").read_text(encoding="utf-8"))
    assert [entry["verdict"] for entry in saved["self_review"]] == ["accepted"]
    assert saved["self_review"][0]["reemitted"]["kind"] == "reemitted"
    assert launches(scenario) == 2  # 元のレビュー 1 回と報告の出し直し 1 回だけ
    planning_document = json.loads(planning.read_text(encoding="utf-8"))
    assert [a["stage"] for a in planning_document["activities"]].count("pre_push_review") == 1
    with pytest.raises(mod.RoleRefusal):
        mod.reemit_report(
            selected,
            request,
            tmp_path / "round" / "self-review-3",
            planning_file=planning,
            previous=first,
            owner=str(tmp_path / "round"),
            adapter_loader=self_review_adapter,
        )
    assert launches(scenario) == 2


FINDINGS_HELPERS = Path(__file__).resolve().parents[3] / "scripts/tests/test_review_findings.py"


def saved_fix_check_inputs(tmp_path: Path) -> tuple[dict[str, Any], Path, dict[str, Any], dict[str, Any]]:
    """accept の本文の検査を通る有効な v2 fix_check と、それを保存する run の入力一式を作る。"""
    spec = importlib.util.spec_from_file_location("run_roles_findings_helpers", FINDINGS_HELPERS)
    assert spec is not None and spec.loader is not None
    h: Any = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = h
    spec.loader.exec_module(h)
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "fixture")
    git(repo, "config", "user.name", "Fixture")
    git(repo, "config", "user.email", "fixture@example.invalid")
    (repo / "tool.py").write_text("a = 1\n", encoding="utf-8")
    (repo / "README.md").write_text("LIMIT_VALUE を守る\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    source = git(repo, "rev-parse", "HEAD")
    (repo / "tool.py").write_text("a = LIMIT_VALUE\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "fix")
    target = git(repo, "rev-parse", "HEAD")
    fix_id = f"claude-opus-5-5#H-1@{source[:12]}"
    claims = {
        "fix_ids": [fix_id],
        "claims": [
            {"id": "C-1", "fix_id": fix_id, "claim": "LIMIT_VALUE を使う", "source": "Spec Fix F1", "kind": "static"}
        ],
    }
    inventory = h.review_findings.statement_candidates(
        repo, source, target, generated_at="2026-10-08T00:00:00Z", claims=claims
    )
    document = h.document_v2("verified")
    shape = h.fix_check()
    for key in ("mode", "reviewed_head", "fix_check", "findings", "statement_candidates"):
        document[key] = shape[key]
    text = json.dumps(document)
    for old, new in ((h.HEAD, source), (h.FIX, target)):
        text = text.replace(old, new)
    document = json.loads(text)
    document["fix_check"]["fix_ids"] = [fix_id]
    document["statement_candidates"] = {
        "file": f"{target[:12]}.statement-candidates.json",
        "judgments": [{"ids": ["S-1"], "result": "unrelated", "basis": "別の説明"}],
    }
    document["findings"][0]["statement_sites"] = []
    check = {
        "command": "git show HEAD:tool.py",
        "head": target,
        "mode": "executed",
        "exit_code": 0,
        "result": "LIMIT_VALUE を使う",
        "artifact": "tool.py",
    }
    document["fix_evidence"] = {
        "claims": [{"id": "C-1", "result": "holds", "basis": "読んだ", "checks": [check], "findings": []}],
        "files": [
            {
                "path": "tool.py",
                "result": "passed",
                "rule": "AGENTS.md: lint",
                "basis": "lint 実行",
                "checks": [check],
                "findings": [],
            }
        ],
    }
    document["pr"] = {"repository": "usaturn/maatlog-poc", "number": 900}
    h.review_findings.validate_document(document)
    h.review_findings.check_statement_judgments(document, inventory)
    request = {
        "repository": str(repo),
        "source_head": source,
        "revision": target,
        "pr": {"repository": "usaturn/maatlog-poc", "number": 900},
        "prompt": {
            name: f"{name}: inspect all assigned committed input" for name in ("implement", "self-review", "fix-check")
        },
    }
    actor: dict[str, Any] = {
        "model": "fixture",
        "runtime": "pi",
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
    planning = tmp_path / "verified" / f"{source[:12]}.planning.json"
    planning.parent.mkdir()
    planning.write_text(
        json.dumps(
            {
                "schema": "review-findings/v2",
                "kind": "planning",
                "pr": request["pr"],
                "reviewed_head": source,
                "planner": actor,
                "verified_file": f"verified/{source[:12]}.json",
                "stages": {"decide_seconds": None, "fix_seconds": None, "fix_check_seconds": []},
                "fix_checks": [],
                "outcome": "stopped",
                "comment_id": None,
                "activities": [],
                "rework": [],
            }
        )
    )
    review_dir = tmp_path / "fix-staging"
    review_dir.mkdir()
    verified_file = review_dir / "verified-input.json"
    verified_file.write_text(
        json.dumps(
            {
                "schema": "review-findings/v1",
                "kind": "verified",
                "mode": "cycle",
                "pr": request["pr"],
                "reviewed_head": source,
                "base": source,
                "verifier": {"model": "fixture", "runtime": "pi"},
                "skill": {"path": ".agents/skills/review-verify/SKILL.md", "sha256": "0" * 64},
                "timing": {"started_at": "2026-10-08T06:00:00Z", "finished_at": "2026-10-08T06:00:00Z", "seconds": 0},
                "inputs": [],
                "coverage": {"closed": [], "remaining": []},
                "findings": [],
                "accuracy": {"reviewers": [], "find_seconds": {}, "verify_seconds": 0},
            }
        )
    )
    fix_input = {
        "repository": str(repo),
        "from": source,
        "to": target,
        "fix_ids": [fix_id],
        "fix_sections": "## Fix\nCorrect the introduced defect; relevant checks passed.",
        "verified_file": str(verified_file),
        "review_dir": str(review_dir),
    }
    return request, planning, fix_input, {"verified": document, "inventory": inventory}


class SavedResultAdapter:
    """fix-check の担当が依頼の token と request.json の SHA-256 で本文を保存し、最終応答を失う。"""

    capabilities = Capabilities()

    def __init__(self, body: dict[str, Any]) -> None:
        self.body = body

    def __call__(self, runtime: str) -> SavedResultAdapter:
        return self

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        code = (
            "import hashlib, json, pathlib, re, sys\n"
            "request = json.load(sys.stdin)\n"
            "role_prompts = json.loads(request['prompt'].split('approval.\\n', 1)[1])['role_prompts']\n"
            "token = re.search(r'\"token\": \"([0-9a-f]{32})\"', role_prompts['fix-check']).group(1)\n"
            "directory = pathlib.Path(sys.argv[1]).parent\n"
            "request_sha256 = hashlib.sha256((directory / 'request.json').read_bytes()).hexdigest()\n"
            f"body = json.loads({json.dumps(json.dumps(self.body))})\n"
            "body.update(token=token, request_sha256=request_sha256)\n"
            "(directory / 'fix-check-result.json').write_text(\n"
            "    json.dumps(body, ensure_ascii=False), encoding='utf-8')\n"
        )
        return LaunchSpec(
            argv=(sys.executable, "-c", code, str(context.receipt_path)),
            stdin=context.request.model_dump_json().encode(),
        )

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        identity = Identity(model=context.agent.model, session_id="fake-session")
        if not context.receipt_path.exists():
            return AdapterOutcome(identity=identity, state="response_failed")
        return AdapterOutcome(Receipt.model_validate_json(context.receipt_path.read_bytes()), identity)


def test_saved_fix_check_result_with_a_runner_secret_is_never_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """照合用の欄が正しく本文が公開できる保存結果でも、runner の秘密の実値を含めば受け取らない。

    認証情報の漏れを守る表に出ない失敗の代表。秘密を含まない対照は同じ経路で受け取るので、
    秘密の検査だけが拒否の理由になっていることを確かめる。
    """
    secret = "fixture-runner-secret-value"
    monkeypatch.setenv("FIXTURE_API_KEY", secret)
    for leak in (True, False):
        case = tmp_path / ("leak" if leak else "clean")
        case.mkdir()
        request, planning, fix_input, body = saved_fix_check_inputs(case)
        basis = "読んだ committed tool.py"
        if leak:
            basis += " " + secret
        body["verified"]["fix_evidence"]["claims"][0]["basis"] = basis
        body["verified"]["skill"] = {
            "path": ".agents/skills/review-verify/SKILL.md",
            "sha256": hashlib.sha256(mod.verifier.SKILL.read_bytes()).hexdigest(),
        }
        batch = mod.run(
            config("self", "b"),
            "self-review",
            request,
            case / "run",
            planning_file=planning,
            fix_input=fix_input,
            adapter_loader=SavedResultAdapter(body),
        )
        receipt_dir = batch.artifact_dir / "fix-check-receipt"
        saved = json.loads((receipt_dir / "dispatch.json").read_text(encoding="utf-8"))
        roles = json.loads((batch.artifact_dir / "roles.json").read_text(encoding="utf-8"))
        review_dir = Path(fix_input["review_dir"])
        if leak:
            assert saved["saved_result"]["unavailable"] is not None
            assert roles["saved_fix_check"] is None
            payload, _, _ = mod.verifier.saved_result_payload(saved, saved["batch"])
            assert payload is None
            with pytest.raises(mod.verifier.AcceptError):
                mod.verifier.accept(receipt_dir)
            assert not (review_dir / "verified").exists()
        else:
            assert saved["saved_result"]["unavailable"] is None
            assert roles["saved_fix_check"] is not None and roles["rejection"] is None
            result = mod.verifier.accept(receipt_dir)
            assert sorted(Path(path).name for path in result.values()) == sorted(
                path.name for path in (review_dir / "verified").iterdir()
            )
            published = json.loads(Path(result["fix_check"]).read_text(encoding="utf-8"))
            assert published["fix_evidence"]["claims"][0]["basis"] == basis
