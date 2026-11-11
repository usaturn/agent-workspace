"""設定役割の実行・回数制限・fix-check受取を実Gitとfake adapterで確かめる。"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tools.agent_runner import Config, ConfigError, RunnerError
from tools.agent_runner.adapters import AdapterContext, AdapterOutcome, Capabilities, LaunchSpec
from tools.agent_runner.models import Agent, Assignment, Identity, Receipt, Role, Runtime, Workflow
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
receipt.update(status='success', payload={'role': request['role']})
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
        return AdapterOutcome(
            Receipt.model_validate_json(context.receipt_path.read_bytes()),
            Identity(model=context.agent.model, session_id="fake-session"),
        )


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
    planning = tmp_path / "planning.json"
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


def test_environment_preflight_does_not_launch_or_consume_review(inputs: Any, tmp_path: Path) -> None:
    from tools.agent_runner.workspace import CheckoutAuditError, create_worktree

    request, planning, fix_input = inputs
    root = Path(request["repository"])
    external = create_worktree(root, "HEAD", tmp_path / "旧 checkout\n移動前")
    shutil.rmtree(external)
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


def test_change_in_the_fix_worktree_is_refused_by_cli(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """担当が修正を commit する worktree を書き換えたら、CLI が報告し成功扱いしない（#756）。"""
    request = inputs[0]
    worktree = fix_worktree(inputs, tmp_path)
    request["repository"] = str(worktree)

    class Stray(FakeAdapter):
        def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
            (worktree / "stray.txt").write_text("written outside the runner worktree")
            return super().collect(context, stdout_path, stderr_path)

    original_run = mod.run

    def run_with_stray(*args: Any, **kwargs: Any) -> Any:
        return original_run(*args, adapter_loader=Stray(), **kwargs)

    def load_fixture_config(*args: Any, **kwargs: Any) -> Config:
        return config()

    monkeypatch.setattr(mod, "load_config", load_fixture_config)
    monkeypatch.setattr(mod, "run", run_with_stray)
    request_file = tmp_path / "request.json"
    request_file.write_text(json.dumps(request))
    status = mod.main(
        ["--phase", "implement", "--request", str(request_file), "--output-dir", str(tmp_path / "implement")]
    )
    reported = json.loads(capsys.readouterr().out)
    assert reported["outside_changes"] == [str(worktree)]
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


def test_recover_from_unperformed_reservation_runs_once(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """予約の後・起動の前に失敗した run は、正しい staging なら 1 回だけ復旧できる（無限の再試行にしない）。"""
    request, planning, _ = inputs
    first_output = tmp_path / "run"
    original = mod.run_workflow

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RunnerError("output_io")

    monkeypatch.setattr(mod, "run_workflow", broken)
    with pytest.raises(RunnerError):
        launch(inputs, tmp_path, config(), adapter_loader=FakeAdapter())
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
            adapter_loader=FakeAdapter(),
        )
    assert not (tmp_path / "third").exists()


def test_recover_from_rejects_a_run_that_launched_a_reviewer(
    inputs: tuple[dict[str, Any], Path, dict[str, Any]], tmp_path: Path, parent: Path
) -> None:
    """試行のディレクトリがある（レビューが実施された可能性がある）run は未実施と判断しない。"""
    request, planning, _ = inputs
    first_output = tmp_path / "run"
    launch(inputs, tmp_path, config("a", "self"), adapter_loader=FakeAdapter())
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
            adapter_loader=FakeAdapter(),
        )
    assert not planning.with_name(planning.name + ".recovery").exists()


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
