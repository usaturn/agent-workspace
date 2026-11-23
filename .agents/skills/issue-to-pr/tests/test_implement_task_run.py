"""Run implement_task.py's runner path against real Git worktrees with a scripted fake agent."""

from __future__ import annotations

import errno
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import Future
from pathlib import Path
from threading import Thread
from typing import Any, cast

import pytest

from tools.agent_runner import Config
from tools.agent_runner.adapters import AdapterContext, AdapterOutcome, Capabilities, LaunchSpec
from tools.agent_runner.models import (
    Agent,
    Assignment,
    BatchResult,
    CollectionDiagnostic,
    CollectionReason,
    Identity,
    Receipt,
    Role,
    Workflow,
)

pytest_plugins = ("tools.test_support.plugin",)
# 偽の担当（PROGRAM）だけを起動するので、runner の担当（AGENT_RUNNER_DEPTH=1）の中でもテストの中だけ depth を外す
pytestmark = pytest.mark.usefixtures("outside_runner")

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "implement_task.py"
SPEC = importlib.util.spec_from_file_location("issue_implement_task_run", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
mod: Any = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = mod
SPEC.loader.exec_module(mod)

ROOT = Path(__file__).resolve().parents[4]
ISSUE_BUDGET = ROOT / ".agents" / "scripts" / "issue_budget.py"
RUN_RECORD = Path(__file__).resolve().parents[1] / "scripts" / "run_record.py"
RECORD_SPEC = importlib.util.spec_from_file_location("issue_run_record", RUN_RECORD)
assert RECORD_SPEC is not None and RECORD_SPEC.loader is not None
record_mod: Any = importlib.util.module_from_spec(RECORD_SPEC)
sys.modules[RECORD_SPEC.name] = record_mod
RECORD_SPEC.loader.exec_module(record_mod)

# 偽の担当。runner の worktree でシナリオの手順を実行し、TaskResult を receipt の payload にする。
# commit の "HEAD"・"HEAD~1" は、手順の後の worktree のその commit に置き換える
PROGRAM = """
import json, pathlib, subprocess, sys, time
request = json.load(sys.stdin)
scenario = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'))
work = pathlib.Path(request['work_dir'])
def git(*args):
    return subprocess.run(['git', '-C', str(work), *args], check=True, capture_output=True, text=True).stdout.strip()
for step in scenario.get('steps', []):
    kind = step['kind']
    if kind == 'write':
        path = work / step['path']
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(step.get('content', 'changed\\n'), encoding='utf-8')
    elif kind == 'delete':
        (work / step['path']).unlink()
    elif kind == 'move':
        (work / step['to']).parent.mkdir(parents=True, exist_ok=True)
        git('mv', step['from'], step['to'])
    elif kind == 'commit':
        git('add', '-A')
        git('-c', 'user.name=Fake', '-c', 'user.email=fake@example.invalid', 'commit', '-qm', 'fake')
    elif kind == 'git':
        git(*step['args'])
    elif kind == 'outside':
        pathlib.Path(step['path']).write_text('outside\\n', encoding='utf-8')
    elif kind == 'wait':
        path = pathlib.Path(step['path'])
        deadline = time.monotonic() + 20
        while not path.exists():
            if time.monotonic() >= deadline:
                raise TimeoutError(path)
            time.sleep(0.01)
payload = dict(scenario['payload'])
if payload.get('commit') in ('HEAD', 'HEAD~1'):
    payload['commit'] = git('rev-parse', payload['commit'])
if not scenario.get('no_receipt'):
    receipt = {key: request[key] for key in ('schema_version', 'run_id', 'request_id', 'agent_id', 'role')}
    receipt.update(status='success', payload=payload)
    pathlib.Path(sys.argv[2]).write_text(json.dumps(receipt), encoding='utf-8')
sys.stdout.write(scenario.get('stdout', ''))
sys.exit(scenario.get('exit_code', 0))
"""


class FakeAdapter:
    capabilities = Capabilities()

    def __call__(self, runtime: str) -> FakeAdapter:
        return self

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        return LaunchSpec(
            argv=(*context.agent.command, str(context.receipt_path)),
            stdin=context.request.model_dump_json().encode(),
        )

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        return AdapterOutcome(
            Receipt.model_validate_json(context.receipt_path.read_bytes()),
            Identity(model=context.agent.model, session_id=f"session-{context.agent.model}"),
        )


# 診断の試験用の担当。生出力（stdout）に sentinel を書いて終了 0 で終わり、receipt は書かない
SENTINEL = "SENTINEL-995 診断マーカー"
SILENT_PROGRAM = f"import sys; sys.stdout.buffer.write({SENTINEL!r}.encode('utf-8'))"


class DiagnosticAdapter:
    """終了 0・停止確認済みの担当を、収集の診断付きの response_failed にする偽の adapter。"""

    capabilities = Capabilities()

    def __init__(self, reason: CollectionReason) -> None:
        self.reason: CollectionReason = reason

    def __call__(self, runtime: str) -> DiagnosticAdapter:
        return self

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        return LaunchSpec(argv=tuple(context.agent.command), stdin=context.request.model_dump_json().encode())

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        return AdapterOutcome(
            state="response_failed",
            reported_state="success",
            identity=Identity(model=context.agent.model),
            collection_diagnostic=CollectionDiagnostic(reason=self.reason, terminal="success"),
        )


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def test_record_self_requires_passing_checks_before_recording(fx: Fixture) -> None:
    # 引き取った Task を検証なしで記録すると、確かめていない commit が完了として連鎖に入る
    session = fx.tmp / "session"
    session.mkdir()
    plan = {
        "repository": "usaturn/agent-workspace",
        "issue": 1248,
        "worktree": str(fx.feature),
        "branch": "feature",
        "base": fx.revision,
        "spec": str(fx.tmp / "spec.md"),
        "plan": str(fx.tmp / "plan.md"),
    }
    (session / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    started = mod.self_start(session)
    work = Path(started["worktree"])
    (work / "src/a.py").write_text("a = 3\n", encoding="utf-8")
    git(work, "add", "src/a.py")
    git(work, "commit", "-qm", "takeover")
    own = git(work, "rev-parse", "HEAD")
    run_dir = Path(started["run_dir"])
    request = fx.request(task="Task 2: 引き取った Task", branch="feature", revision=started["revision"])
    marker = fx.tmp / "check-ran"
    failing = mod.SelfChecks.model_validate(
        {
            "commands": [
                {
                    "argv": [
                        sys.executable,
                        "-c",
                        f"import pathlib; pathlib.Path({str(marker)!r}).touch(); raise SystemExit(1)",
                    ]
                }
            ]
        }
    )

    refused = mod.record_self(run_dir, request, failing)

    assert refused["status"] == "refused"
    assert marker.exists()
    assert not mod.task_record_path(run_dir).exists()
    assert git(fx.feature, "rev-parse", "HEAD") == fx.revision
    assert mod.adopted_from_session(session)[0] == fx.revision

    passing = mod.SelfChecks.model_validate({"commands": [{"argv": [sys.executable, "-c", "print('検証 ok')"]}]})
    recorded = mod.record_self(run_dir, request, passing)

    assert recorded["status"] == "recorded"
    assert mod.task_record_path(run_dir).exists()
    assert git(fx.feature, "rev-parse", "HEAD") == own
    assert mod.adopted_from_session(session)[0] == own


def test_record_self_retry_keeps_the_isolation_of_this_task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fx = Fixture(tmp_path, "feat ure-é")
    session = fx.tmp / "session"
    session.mkdir()
    plan = {
        "repository": "usaturn/agent-workspace",
        "issue": 1248,
        "worktree": str(fx.feature),
        "branch": "feature",
        "base": fx.revision,
        "spec": str(fx.tmp / "spec.md"),
        "plan": str(fx.tmp / "plan.md"),
    }
    plan_path = session / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    started = mod.self_start(session)
    run_dir = Path(started["run_dir"])
    work = Path(started["worktree"])
    (work / "src/a.py").write_text("a = 3\n", encoding="utf-8")
    git(work, "add", "src/a.py")
    git(work, "commit", "-qm", "takeover")
    git(fx.feature, "commit", "--allow-empty", "-qm", "external")
    request = fx.request(task="Task 2: 引き取った Task", branch="feature", revision=started["revision"])
    checks = mod.SelfChecks.model_validate(
        {"commands": [{"argv": [sys.executable, "-c", "import sys; print(sys.argv[1])", "検証\nの引数"]}]}
    )
    write_json_atomic = mod._write_json_atomic

    def fail_import_intent(path: Path, payload: object) -> None:
        if path.name == "import.json":
            raise OSError(errno.ENOSPC, "no space left on device")
        write_json_atomic(path, payload)

    with monkeypatch.context() as patch:
        patch.setattr(mod, "_write_json_atomic", fail_import_intent)
        with pytest.raises(mod._SelfWriteError):
            mod.record_self(run_dir, request, checks)

    target = json.loads(plan_path.read_text(encoding="utf-8"))["worktree"]
    assert target != str(fx.feature)
    recorded = mod.record_self(run_dir, request.model_copy(update={"repository": target}), checks)

    assert recorded["status"] == "recorded"
    record = json.loads(mod.task_record_path(run_dir).read_text(encoding="utf-8"))
    assert record["accept"]["isolation"]["isolated"] is True
    assert record["accept"]["isolation"]["worktree"] == target
    assert recorded["isolation"]["isolated"] is True


def budget(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(ISSUE_BUDGET), *args], capture_output=True, text=True, check=False)


class Fixture:
    def __init__(self, tmp_path: Path, feature_name: str = "feature") -> None:
        self.tmp = tmp_path
        self.main = tmp_path / "repo"
        self.main.mkdir()
        git(self.main, "init", "-q", "-b", "main")
        git(self.main, "config", "user.name", "Fixture")
        git(self.main, "config", "user.email", "fixture@example.invalid")
        for name, content in {"src/a.py": "a = 1\n", "docs/x.md": "x\n"}.items():
            path = self.main / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        git(self.main, "add", "-A")
        git(self.main, "commit", "-qm", "base")
        self.feature = tmp_path / feature_name
        git(self.main, "worktree", "add", "-q", "-b", "feature", str(self.feature))
        self.revision = git(self.feature, "rev-parse", "HEAD")
        self.output = tmp_path / "output"

    def scenario(self, name: str, payload: dict[str, object], **fields: object) -> Path:
        path = self.tmp / f"{name}.json"
        path.write_text(json.dumps({"payload": payload, **fields}), encoding="utf-8")
        return path

    def config(self, agent: Path) -> Config:
        return Config(
            agents={
                "a": Agent(runtime="pi", command=[sys.executable, "-c", PROGRAM, str(agent)], model="a", env=["PATH"])
            },
            roles={"implement": Role(writes=True, deadline_seconds=60.0, result_shape="json")},
            workflows={"issue": Workflow(assignments={"implement": Assignment(agents=["a"])})},
        )

    def request(self, **overrides: object) -> Any:
        return mod.TaskRequest.model_validate(
            {
                "repository": str(self.feature),
                "revision": self.revision,
                "task": "Task 1: src を直す",
                "allowed_files": ["src/a.py", "src/new/"],
                "commit_message": "feat: src を直す\n\nCo-Authored-By: Fixture <fixture@example.invalid>",
                "prompt": "src/a.py を直す。\n関連テスト: pytest\n",
                **overrides,
            }
        )

    def run(self, agent: Path, request: Any = None) -> dict[str, Any]:
        return mod.run(self.config(agent), request or self.request(), self.output, adapter_loader=FakeAdapter())


def done(commit: str | None = "HEAD", files: list[str] | None = None, status: str = "DONE") -> dict[str, object]:
    return {
        "status": status,
        "commit": commit,
        "changed_files": files if files is not None else ["src/a.py"],
        "commands": [{"argv": ["pytest", "-q"], "exit_code": 0}],
        "concerns": [],
        "incomplete": [],
        "retained_paths": [],
    }


WRITE_A = {"kind": "write", "path": "src/a.py", "content": "a = 2\n"}
COMMIT = {"kind": "commit"}


@pytest.fixture
def fx(tmp_path: Path) -> Fixture:
    return Fixture(tmp_path)


def test_uncommitted_report_mismatch_is_rejected(fx: Fixture) -> None:
    agent = fx.scenario("a", done(None, ["src/a.py"]), steps=[WRITE_A, {"kind": "write", "path": "src/new/c.py"}])

    assert fx.run(agent)["verdict"] == "rejected"


def test_commit_with_leftover_changes_is_rejected(fx: Fixture) -> None:
    agent = fx.scenario("a", done(), steps=[WRITE_A, COMMIT, {"kind": "write", "path": "src/new/left.py"}])

    assert fx.run(agent)["verdict"] == "rejected"


def test_intermediate_commit_outside_allowed_files_is_rejected(fx: Fixture) -> None:
    # 担当ファイルの外を途中の commit で変え、次の commit で戻す。最終 tree には残らないが、--ff-only で履歴に残る
    steps = [
        {"kind": "write", "path": "docs/secret.txt", "content": "SECRET-VALUE\n"},
        COMMIT,
        {"kind": "delete", "path": "docs/secret.txt"},
        WRITE_A,
        COMMIT,
    ]

    assert fx.run(fx.scenario("a", done(), steps=steps))["verdict"] == "rejected"


def test_merge_commit_in_range_is_rejected(fx: Fixture) -> None:
    # revision の子の commit を feature で作ってから戻し、担当にその commit を merge させる（どちらも担当ファイルの中）
    (fx.feature / "src/new").mkdir(parents=True)
    (fx.feature / "src/new/side.py").write_text("side\n", encoding="utf-8")
    git(fx.feature, "add", "-A")
    git(fx.feature, "commit", "-qm", "side")
    side = git(fx.feature, "rev-parse", "HEAD")
    git(fx.feature, "reset", "-q", "--hard", fx.revision)
    identity = ["-c", "user.name=Fake", "-c", "user.email=fake@example.invalid"]
    merge = {"kind": "git", "args": [*identity, "merge", "-q", "--no-ff", "--no-edit", side]}
    agent = fx.scenario("a", done(files=["src/a.py", "src/new/side.py"]), steps=[WRITE_A, COMMIT, merge])

    summary = fx.run(agent)

    assert summary["verdict"] == "rejected"
    head = git(Path(summary["work_dir"]), "rev-parse", "HEAD")
    assert git(Path(summary["work_dir"]), "rev-list", "--parents", "-n", "1", head).count(" ") == 2


def test_reported_commit_other_than_head_is_rejected(fx: Fixture) -> None:
    # 2 つ目の commit を報告から落とす。報告の commit は revision の子孫で HEAD の祖先
    steps = [WRITE_A, COMMIT, {"kind": "write", "path": "src/new/c.py"}, COMMIT]

    assert fx.run(fx.scenario("a", done(commit="HEAD~1"), steps=steps))["verdict"] == "rejected"


def test_changes_in_the_main_worktree_do_not_reject_the_task(fx: Fixture) -> None:
    # 対象でない main worktree への未追跡・追跡・index・commit の変化は拒否の理由にしない（#1099）
    agent = fx.scenario(
        "a",
        done(),
        steps=[
            WRITE_A,
            COMMIT,
            {"kind": "outside", "path": str(fx.main / "stray.txt")},
            {"kind": "delete", "path": str(fx.main / "stray.txt")},
            {"kind": "outside", "path": str(fx.main / "docs/x.md")},
            {"kind": "git", "args": ["-C", str(fx.main), "add", "docs/x.md"]},
            {"kind": "git", "args": ["-C", str(fx.main), "commit", "-qm", "outside"]},
        ],
    )

    summary = fx.run(agent)

    assert summary["verdict"] == "importable"
    assert summary["outside_changes"] == []


def test_disappeared_registration_outside_the_target_rejects_the_task(fx: Fixture) -> None:
    # 対象でない登録が担当の実行中に消えたら、監査できない登録として assess が拒否する（#1099）
    from tools.agent_runner.workspace import create_worktree

    external = create_worktree(fx.feature, "HEAD", fx.tmp / "external")

    class Disappearing(FakeAdapter):
        def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
            shutil.rmtree(external)
            return super().collect(context, stdout_path, stderr_path)

    agent = fx.scenario("a", done(), steps=[WRITE_A, COMMIT])
    summary = mod.run(fx.config(agent), fx.request(), fx.output, adapter_loader=Disappearing())

    assert summary["verdict"] == "rejected"
    assert summary["outside_changes"] == [str(external)]


def test_blocked_asks_for_retry(fx: Fixture) -> None:
    assert fx.run(fx.scenario("a", done(None, [], status="BLOCKED")))["verdict"] == "retry"


def test_blocked_recovery_survives_cleanup(
    fx: Fixture, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    agent = fx.scenario("a", done(None, [], status="BLOCKED"))
    request = fx.tmp / "request.json"
    request.write_text(fx.request().model_dump_json(), encoding="utf-8")
    run = mod.run

    def load_fixture_config(_template: Path, _implement: str | None) -> Config:
        return fx.config(agent)

    def run_with_fake_adapter(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return run(*args, **kwargs, adapter_loader=FakeAdapter())

    monkeypatch.setattr(mod, "load", load_fixture_config)
    monkeypatch.setattr(mod, "run", run_with_fake_adapter)

    assert mod.main(["run", "--request", str(request), "--output-dir", str(fx.output)]) == 1
    recovery = json.loads(capsys.readouterr().out)["recovery"]
    task = json.loads((fx.output / "task.json").read_text(encoding="utf-8"))
    assert task["recovery"] == recovery

    cleaned = mod.cleanup(fx.output)

    assert cleaned["removed_run_dir"]
    record = json.loads(Path(cleaned["task_record"]).read_text(encoding="utf-8"))
    assert record["summary"]["recovery"] == recovery


def test_result_with_unknown_keys_is_accepted(fx: Fixture) -> None:
    result: dict[str, object] = {
        **done(),
        "commands": [{"argv": ["pytest", "-q"], "exit_code": 0, "note": "supplement"}],
        "note": "supplement",
    }
    agent = fx.scenario("a", result, steps=[WRITE_A, COMMIT])

    summary = fx.run(agent)

    assert summary["verdict"] == "importable"
    reported = git(Path(summary["work_dir"]), "rev-parse", "HEAD")
    accepted = mod.accept(fx.output)
    assert accepted["commit"] == reported
    assert git(fx.feature, "rev-parse", "HEAD") == reported
    assert (fx.feature / "src/a.py").read_text(encoding="utf-8") == "a = 2\n"


def test_result_with_unknown_status_fails(fx: Fixture) -> None:
    # TaskResult に無い status を、変更が無いことから no_changes（変更不要）にしない
    agent = fx.scenario("a", {**done(None, []), "status": "FAILED"})

    assert fx.run(agent)["verdict"] == "failed"


def test_unconfirmed_stop_fails(fx: Fixture) -> None:
    fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]))
    record = json.loads((fx.output / "task.json").read_text(encoding="utf-8"))
    batch = BatchResult.model_validate_json(json.dumps(record["batch"]))
    batch.results[0].attempts[0].stop_confirmed = False

    assert mod.assess(fx.request(), batch).verdict == "failed"


def test_unconfirmed_stop_forbids_takeover(fx: Fixture) -> None:
    # 停止を確かめられない担当がいるのに引き取りを許すと、まだ動いている担当と同じ作業を書き込む
    summary = fx.run(fx.scenario("a", {**done(None, []), "status": "FAILED"}))
    record = json.loads((fx.output / "task.json").read_text(encoding="utf-8"))
    batch = BatchResult.model_validate_json(json.dumps(record["batch"]))

    stopped = mod.recovery_of(batch, mod.assess(fx.request(), batch), pinned=False)
    batch.results[0].attempts[0].stop_confirmed = False
    unstopped = mod.recovery_of(batch, mod.assess(fx.request(), batch), pinned=False)

    assert summary["verdict"] == "failed"
    assert summary["recovery"] == stopped
    assert stopped["takeover"] is True
    assert unstopped["retry"] is False
    assert unstopped["takeover"] is False
    assert "stop_unconfirmed" in unstopped["blockers"]


def test_run_refuses_to_launch_while_an_unconfirmed_request_remains(fx: Fixture) -> None:
    # 停止を確かめていない前の依頼が残るまま別の名前で起動すると、二つの担当が同じ Task を並行して書く
    session = fx.tmp / "session"
    session.mkdir()
    first = session / "task-1-attempt-1"
    mod.run(
        fx.config(fx.scenario("a", done(), steps=[WRITE_A, COMMIT])), fx.request(), first, adapter_loader=FakeAdapter()
    )
    record_path = first / "task.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["batch"]["results"][0]["attempts"][0]["stop_confirmed"] = False
    record_path.write_text(json.dumps(record), encoding="utf-8")
    marker = fx.tmp / "launched.marker"
    second = session / "task-1-attempt-2"
    agent = fx.scenario("b", done(), steps=[{"kind": "outside", "path": str(marker)}, WRITE_A, COMMIT])

    with pytest.raises(mod.TaskInputError):
        mod.run(fx.config(agent), fx.request(), second, adapter_loader=FakeAdapter())

    assert not marker.exists()
    assert not second.exists()
    assert not mod.pending_path(second).exists()


def test_run_refuses_main_checkout(fx: Fixture) -> None:
    with pytest.raises(mod.TaskInputError):
        fx.run(fx.scenario("a", done()), fx.request(repository=str(fx.main)))


def test_rename_out_of_allowed_files_is_rejected(fx: Fixture) -> None:
    agent = fx.scenario(
        "a", done(None, ["src/a.py", "docs/a.py"]), steps=[{"kind": "move", "from": "src/a.py", "to": "docs/a.py"}]
    )

    assert fx.run(agent)["verdict"] == "rejected"


# --- accept と cleanup ----------------------------------------------------------------------------------------------


def registered(repo: Path) -> list[str]:
    output = git(repo, "worktree", "list", "--porcelain")
    return [line.removeprefix("worktree ") for line in output.splitlines() if line.startswith("worktree ")]


def test_preserve_keeps_a_running_attempt_registered_and_recorded(fx: Fixture) -> None:
    ready = fx.tmp / "ready"
    resume = fx.tmp / "resume"
    agent = fx.scenario(
        "a",
        done(),
        steps=[WRITE_A, COMMIT, {"kind": "outside", "path": str(ready)}, {"kind": "wait", "path": str(resume)}],
    )
    result: Future[dict[str, Any]] = Future()

    def run_task() -> None:
        try:
            result.set_result(fx.run(agent))
        except BaseException as error:
            result.set_exception(error)

    worker = Thread(target=run_task, daemon=True)
    worker.start()
    try:
        deadline = time.monotonic() + 10
        while not ready.exists():
            if result.done():
                pytest.fail(f"runner finished before the handshake: {result.result()}")
            assert time.monotonic() < deadline, "the fake agent did not signal readiness"
            time.sleep(0.01)

        [work] = fx.output.glob("*/attempt-*/worktree")
        commit = git(work, "rev-parse", "HEAD")
        preserved = mod.preserve(fx.main / ".." / fx.output.name)

        assert str(work) in registered(fx.main)
        assert fx.output.is_dir()
        assert preserved["retained"]
        [kept] = preserved["preserved_commits"]
        assert kept["path"] == str(work)
        assert kept["commit"] == commit
        assert git(fx.main, "rev-parse", "--verify", kept["ref"]) == commit
        record_path = Path(preserved["task_record"])
        record = json.loads(record_path.read_text(encoding="utf-8"))
        assert record["cleanup"]["preserved_commits"] == preserved["preserved_commits"]
        assert record["accept"] is None
    finally:
        resume.touch()
        worker.join(timeout=10)
        assert not worker.is_alive(), "runner did not finish after the handshake"

    assert result.result()["verdict"] == "importable"
    mod.accept(fx.output)
    cleaned = mod.cleanup(fx.output)

    assert str(work) not in registered(fx.main)
    assert not fx.output.exists()
    assert git(fx.feature, "rev-parse", "HEAD") == commit
    assert cleaned["preserved_commits"] == preserved["preserved_commits"]
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["cleanup"]["preserved_commits"] == cleaned["preserved_commits"]
    assert record["accept"]["state"] == "accepted"


def test_accept_commits_uncommitted_changes_with_message(fx: Fixture) -> None:
    # 利用者の設定（commit.cleanup=strip）でも、helper の commit はメッセージの行頭の # を削らない
    git(fx.main, "config", "commit.cleanup", "strip")
    message = "feat: src を直す\n\n# 行頭の # も残す\nCo-Authored-By: Fixture <fixture@example.invalid>"
    agent = fx.scenario(
        "a", done(None, ["src/a.py", "src/new/c.py"]), steps=[WRITE_A, {"kind": "write", "path": "src/new/c.py"}]
    )
    fx.run(agent, fx.request(commit_message=message))

    accepted = mod.accept(fx.output)

    assert accepted["helper_commit"] is True
    assert git(fx.feature, "rev-parse", "HEAD") == accepted["commit"]
    assert git(fx.feature, "log", "-1", "--format=%B") == message
    assert git(fx.feature, "rev-parse", "HEAD~1") == fx.revision
    changed = git(fx.feature, "diff", "--name-only", fx.revision, "HEAD").splitlines()
    assert sorted(changed) == ["src/a.py", "src/new/c.py"]


def test_accept_refuses_non_importable(fx: Fixture) -> None:
    agent = fx.scenario("a", done(files=["docs/x.md"]), steps=[{"kind": "write", "path": "docs/x.md"}, COMMIT])
    fx.run(agent)

    with pytest.raises(mod.AcceptRefused):
        mod.accept(fx.output)

    assert git(fx.feature, "rev-parse", "HEAD") == fx.revision
    refused = json.loads((fx.output / "accept.json").read_text(encoding="utf-8"))
    assert refused["state"] == "refused"
    assert refused["reason"]
    cleaned = mod.cleanup(fx.output)
    record = json.loads(Path(cleaned["task_record"]).read_text(encoding="utf-8"))
    assert record["accept"] == refused


REPORT = "作業報告: src/a.py を直し、pytest を実行して通った。\n確認: 2 件\n"


def test_result_less_attempt_with_out_of_scope_commit_is_not_imported(fx: Fixture) -> None:
    # 担当が範囲外のファイルを commit し、結果を返さずに文章だけを出して終わる
    steps = [WRITE_A, {"kind": "write", "path": "docs/x.md", "content": "y\n"}, COMMIT]
    agent = fx.scenario("a", done(), steps=steps, no_receipt=True, stdout=REPORT)

    result = fx.run(agent)

    assert result["verdict"] == "failed"
    assert result["reconstruction"] is None
    assert any("docs/x.md" in reason for reason in result["reasons"])
    with pytest.raises(mod.AcceptRefused):
        mod.accept(fx.output)
    assert git(fx.feature, "rev-parse", "HEAD") == fx.revision


def test_result_less_committed_attempt_is_kept_and_imported(fx: Fixture) -> None:
    agent = fx.scenario("a", done(), steps=[WRITE_A, COMMIT], no_receipt=True, stdout=REPORT)

    result = fx.run(agent)

    work = Path(result["work_dir"])
    commit = git(work, "rev-parse", "HEAD")
    assert result["verdict"] == "importable"
    assert result["reconstruction"]["commit"] == commit
    assert work.is_dir()
    accepted = mod.accept(fx.output)
    assert accepted["commit"] == commit
    assert git(fx.feature, "rev-parse", "HEAD") == commit
    cleaned = mod.cleanup(fx.output)
    saved = Path(cleaned["raw_outputs"][0]["path"])
    assert saved.read_text(encoding="utf-8") == REPORT
    assert not fx.output.exists()


def test_retained_paths_outside_agents_tmp_are_reported_and_recorded(
    fx: Fixture, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    agents = tmp_path / "parent" / "tmp" / "agents"
    agents.mkdir(parents=True)
    monkeypatch.setattr(mod, "agents_tmp_root", lambda: Path(os.path.realpath(agents)))
    outside = tmp_path / "outside.log"
    outside.write_text("log\n", encoding="utf-8")
    link = agents / "link.log"
    link.symlink_to(outside)
    fixed = "/tmp/verify-1079-task1.log"  # 作らない。申告だけ
    inside = str(agents / "issue-1-implement.abcdefgh" / "verify.log")  # 作らない
    payload = {**done(), "retained_paths": [fixed, inside, str(link)]}

    summary = fx.run(fx.scenario("a", payload, steps=[WRITE_A, COMMIT]))

    assert summary["verdict"] == "importable"
    assert summary["reasons"] == []
    assert summary["retained_outside_agents_tmp"] == [fixed, str(link)]

    link.unlink()
    mod.accept(fx.output)
    cleaned = mod.cleanup(fx.output)
    record = json.loads(Path(cleaned["task_record"]).read_text(encoding="utf-8"))
    assert record["summary"]["retained_outside_agents_tmp"] == summary["retained_outside_agents_tmp"]


def test_retained_paths_of_a_failed_attempt_are_reported_and_recorded(
    fx: Fixture, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    agents = tmp_path / "parent" / "tmp" / "agents"
    agents.mkdir(parents=True)
    monkeypatch.setattr(mod, "agents_tmp_root", lambda: Path(os.path.realpath(agents)))
    reported = "/tmp/verify-1079-task1.log"  # 作らない。申告だけ
    payload = {**done(None, []), "retained_paths": [reported]}

    summary = fx.run(fx.scenario("a", payload, exit_code=1))

    assert summary["verdict"] == "failed"
    assert summary["reasons"] == ["runner: response_failed"]
    assert summary["retained_outside_agents_tmp"] == [reported]

    cleaned = mod.cleanup(fx.output)
    assert cleaned["removed_run_dir"]
    record = json.loads(Path(cleaned["task_record"]).read_text(encoding="utf-8"))
    assert record["summary"]["retained_outside_agents_tmp"] == summary["retained_outside_agents_tmp"]


def test_cleanup_preserves_task_record_without_corrupting_budget(fx: Fixture, tmp_path: Path) -> None:
    request = fx.request()
    ledger = tmp_path / "budget.jsonl"
    started = budget("start", "--ledger", str(ledger), "--budget-minutes", "30")
    assert started.returncode == 0
    assert budget("show", "--ledger", str(ledger)).returncode == 0
    summary = fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]), request)
    accepted = mod.accept(fx.output)

    cleaned = mod.cleanup(fx.output)

    assert budget("show", "--ledger", str(ledger)).returncode == 0
    ended = budget("mark", "--ledger", str(ledger), "--event", "end", "--reason", "Task 1 の確認")
    assert ended.returncode == 0
    assert budget("show", "--ledger", str(ledger)).returncode == 0
    assert record_mod._show_budget(ledger).state == "ended"

    record_path = Path(cleaned["task_record"])
    assert record_path == mod.task_record_path(fx.output).absolute()
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert mod.TaskRecord.model_validate_json(record_path.read_bytes()).task == request.task
    assert record["run_dir"] == str(fx.output)
    assert record["revision"] == request.revision
    assert record["summary"]["identity"] == summary["identity"]
    assert record["summary"]["requested_agent"] == summary["requested_agent"]
    assert record["summary"]["actual_agent"] == summary["actual_agent"]
    assert [attempt["elapsed_seconds"] for attempt in record["summary"]["attempts"]] == [
        attempt["elapsed_seconds"] for attempt in summary["attempts"]
    ]
    assert record["accept"]["state"] == "accepted"
    assert record["accept"]["commit"] == accepted["commit"]
    assert record["cleanup"] == {
        "removed_worktrees": [summary["work_dir"]],
        "retained": [],
        "preserved_commits": [],
    }
    assert not fx.output.exists()
    assert git(fx.feature, "rev-parse", "HEAD") == accepted["commit"]


def test_run_refuses_run_dir_name_used_by_a_task_record(fx: Fixture) -> None:
    fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]))
    mod.cleanup(fx.output)
    assert not fx.output.exists()

    with pytest.raises(mod.TaskInputError):
        fx.run(fx.scenario("b", done(), steps=[WRITE_A, COMMIT]))


def test_cleanup_retains_dirty_worktree(fx: Fixture, capsys: pytest.CaptureFixture[str]) -> None:
    agent = fx.scenario("a", done(), steps=[WRITE_A, COMMIT, {"kind": "write", "path": "src/new/left.py"}])
    summary = fx.run(agent)

    code = mod.main(["cleanup", "--run-dir", str(fx.output)])

    assert code == 1
    payload = json.loads(capsys.readouterr().out)
    [retained] = payload["retained"]
    assert retained["path"] == summary["work_dir"]
    assert "untracked" in retained["reason"].lower()
    assert payload["task_record"] == str(mod.task_record_path(fx.output))
    record = json.loads(Path(payload["task_record"]).read_text(encoding="utf-8"))
    assert record["cleanup"] == {
        "removed_worktrees": [],
        "retained": payload["retained"],
        "preserved_commits": payload["preserved_commits"],
    }
    # commit 済みで未 commit の変更も残る試行は、ref に残したうえで worktree を残す
    assert [item["commit"] for item in payload["preserved_commits"]] == [
        git(Path(summary["work_dir"]), "rev-parse", "HEAD")
    ]
    assert fx.output.is_dir()
    assert summary["work_dir"] in registered(fx.main)


def test_cleanup_keeps_worktree_when_git_admin_is_read_only(
    fx: Fixture, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]))
    work = Path(summary["work_dir"])
    admin = Path(git(work, "rev-parse", "--absolute-git-dir")).resolve()
    listing = git(fx.main, "worktree", "list", "--porcelain")
    create_temp = tempfile.mkstemp
    command = ["cleanup", "--run-dir", str(fx.output)]

    for read_only in (admin.parent, admin):

        def refuse_write(*args: Any, _read_only: Path = read_only, **kwargs: Any) -> tuple[int, str]:
            if Path(kwargs["dir"]).resolve() == _read_only:
                raise OSError(errno.EROFS, os.strerror(errno.EROFS))
            return cast(tuple[int, str], create_temp(*args, **kwargs))

        with monkeypatch.context() as patch:
            patch.setattr(tempfile, "mkstemp", refuse_write)
            code = mod.main(command)
        assert work.is_dir()
        [retained] = json.loads(capsys.readouterr().out)["retained"]
        assert git(fx.main, "worktree", "list", "--porcelain") == listing
        assert fx.output.is_dir()
        assert code == 1
        assert retained["path"] == str(work)
        assert "read-only" in retained["reason"].lower() or "permission" in retained["reason"].lower()

    assert mod.main(command) == 0
    assert json.loads(capsys.readouterr().out)["retained"] == []
    assert not work.exists()
    assert str(work) not in registered(fx.main)
    assert not fx.output.exists()


def test_cleanup_keeps_unimported_commit_in_a_ref(fx: Fixture) -> None:
    # 担当が commit した後で failed と判定された試行（#956）。cleanup が worktree を外しても commit を失わない
    summary = fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]))
    work = Path(summary["work_dir"])
    commit = git(work, "rev-parse", "HEAD")
    task = fx.output / "task.json"
    record = json.loads(task.read_text(encoding="utf-8"))
    record["assessment"] = {"verdict": "failed", "reasons": ["runner: awaiting_authentication"]}
    task.write_text(json.dumps(record), encoding="utf-8")

    cleaned = mod.cleanup(fx.output)

    assert cleaned["retained"] == []
    assert cleaned["removed_worktrees"] == [str(work)]
    assert str(work) not in registered(fx.main)
    [kept] = cleaned["preserved_commits"]
    assert kept["commit"] == commit
    assert kept["path"] == str(work)
    assert git(fx.main, "rev-parse", "--verify", kept["ref"]) == commit
    saved = json.loads(Path(cleaned["task_record"]).read_text(encoding="utf-8"))
    assert saved["summary"]["commit"] is None
    assert saved["cleanup"]["preserved_commits"] == cleaned["preserved_commits"]


def test_cleanup_retry_records_preserved_ref_when_original_path_is_reused(
    fx: Fixture, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]))
    work = Path(summary["work_dir"])
    commit = git(work, "rev-parse", "HEAD")
    relocated = fx.tmp / "relocated"
    git(fx.main, "worktree", "move", str(fx.feature), str(relocated))
    (fx.tmp / "plan.json").write_text(json.dumps({"worktree": str(relocated)}), encoding="utf-8")
    task_record = mod.task_record_path(fx.output)
    write_json_atomic = mod._write_json_atomic

    def fail_task_record(path: Path, payload: object) -> None:
        if path == task_record:
            raise OSError(errno.ENOSPC, "no space left on device")
        write_json_atomic(path, payload)

    argv = ["cleanup", "--run-dir", str(fx.output)]
    with monkeypatch.context() as patch:
        patch.setattr(mod, "_write_json_atomic", fail_task_record)
        assert mod.main(argv) == 2
    capsys.readouterr()
    assert fx.output.is_dir()
    assert str(work) not in registered(fx.main)

    other = fx.tmp / "other-clone"
    git(fx.tmp, "clone", "-q", str(fx.main), str(other))
    git(other, "worktree", "add", "-q", "--detach", str(fx.feature))

    assert mod.main(argv) == 0
    saved = json.loads(task_record.read_text(encoding="utf-8"))
    [kept] = saved["cleanup"]["preserved_commits"]
    assert kept["commit"] == commit
    assert git(fx.main, "rev-parse", "--verify", kept["ref"]) == commit


def test_cleanup_keeps_commit_of_a_missing_registered_attempt_in_a_ref(fx: Fixture) -> None:
    # 本体だけ消えて登録が残る試行（#1101）。登録を外す前に cleanup が commit を ref に残す
    summary = fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]))
    work = Path(summary["work_dir"])
    commit = git(work, "rev-parse", "HEAD")
    shutil.rmtree(work)
    assert git(fx.main, "for-each-ref", "--contains", commit) == ""

    cleaned = mod.cleanup(fx.output)

    [kept] = cleaned["preserved_commits"]
    assert kept["commit"] == commit
    assert kept["path"] == str(work)
    assert git(fx.main, "rev-parse", "--verify", kept["ref"]) == commit
    assert cleaned["removed_worktrees"] == []
    assert [item["path"] for item in cleaned["retained"]] == [str(work)]
    assert str(work) in registered(fx.main)
    saved = json.loads(Path(cleaned["task_record"]).read_text(encoding="utf-8"))
    assert saved["cleanup"]["preserved_commits"] == cleaned["preserved_commits"]


@pytest.mark.parametrize("field", ["stop_confirmed", "sensitive_paths"])
def test_cleanup_retains_unstopped_or_sensitive_attempt(fx: Fixture, field: str) -> None:
    summary = fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]))
    task = fx.output / "task.json"
    record = json.loads(task.read_text(encoding="utf-8"))
    attempt = record["batch"]["results"][0]["attempts"][0]
    if field == "stop_confirmed":
        attempt["stop_confirmed"] = False
    else:
        attempt["sensitive_paths"] = [str(Path(summary["work_dir"]).parent / "receipt.json")]
    task.write_text(json.dumps(record), encoding="utf-8")

    cleaned = mod.cleanup(fx.output)

    assert len(cleaned["retained"]) == 1
    assert cleaned["removed_worktrees"] == []
    record = json.loads(Path(cleaned["task_record"]).read_text(encoding="utf-8"))
    assert record["cleanup"] == {
        "removed_worktrees": [],
        "retained": cleaned["retained"],
        "preserved_commits": [],
    }
    assert fx.output.is_dir()
    assert summary["work_dir"] in registered(fx.main)


def test_accept_refusal_preserves_imported_task_record(fx: Fixture) -> None:
    agent = fx.scenario(
        "a", done(None, ["src/a.py", "src/new/c.py"]), steps=[WRITE_A, {"kind": "write", "path": "src/new/c.py"}]
    )
    fx.run(agent)

    accepted = mod.accept(fx.output)
    accept_file = fx.output / "accept.json"
    first_accept_json = json.loads(accept_file.read_text(encoding="utf-8"))
    assert accepted["helper_commit"] is True
    assert first_accept_json == accepted
    assert git(fx.feature, "rev-parse", "HEAD") == accepted["commit"]

    with pytest.raises(mod.AcceptRefused):
        mod.accept(fx.output)

    assert git(fx.feature, "rev-parse", "HEAD") == accepted["commit"]
    assert json.loads(accept_file.read_text(encoding="utf-8")) == first_accept_json

    cleaned = mod.cleanup(fx.output)
    record = json.loads(Path(cleaned["task_record"]).read_text(encoding="utf-8"))
    assert record["accept"] == first_accept_json


def test_failed_attempt_diagnostic_survives_cleanup(fx: Fixture) -> None:
    # cleanup は RUN_DIR（生ログと task.json）を消す。拒否の起点が違う試行が、記録の上で区別できなくならないこと
    config = Config(
        agents={"a": Agent(runtime="agy", command=[sys.executable, "-c", SILENT_PROGRAM], model="a", env=["PATH"])},
        roles={"implement": Role(writes=True, deadline_seconds=60.0, result_shape="json")},
        workflows={"issue": Workflow(assignments={"implement": Assignment(agents=["a"])})},
    )
    reasons: list[CollectionReason] = ["model_mismatch", "malformed_json"]
    diagnostics: list[dict[str, Any]] = []
    record_texts: list[str] = []
    for index, reason in enumerate(reasons):
        run_dir = fx.tmp / f"output-{index}"
        mod.run(config, fx.request(), run_dir, adapter_loader=DiagnosticAdapter(reason))
        task = json.loads((run_dir / "task.json").read_text(encoding="utf-8"))
        before = task["batch"]["results"][0]["attempts"][0]
        # 担当の出力が collector の読む stdout に届いていること（届いていない run を合格にしない）
        assert SENTINEL in Path(before["stdout_path"]).read_text(encoding="utf-8")

        cleaned = mod.cleanup(run_dir)

        assert cleaned["retained"] == []
        assert not run_dir.exists()
        record_text = Path(cleaned["task_record"]).read_text(encoding="utf-8")
        attempt = json.loads(record_text)["summary"]["attempts"][0]
        assert attempt["collection_diagnostic"] == before["collection_diagnostic"]
        assert attempt["reported_state"] == "success"
        assert attempt["state"] == "response_failed"
        assert attempt["exit_code"] == 0
        assert attempt["stop_confirmed"] is True
        diagnostics.append(attempt["collection_diagnostic"])
        record_texts.append(record_text)

    assert len({diagnostic["reason"] for diagnostic in diagnostics}) == 2
    assert len({diagnostic["terminal"] for diagnostic in diagnostics}) == 1
    assert all(SENTINEL not in text for text in record_texts)


PREP_SENTINEL = "SENTINEL-1003 準備の hook"


def test_preparation_diagnostic_survives_cleanup(fx: Fixture) -> None:
    # runner が CLI の起動前（git worktree add）の失敗に付けた有限の診断が、要約と回収後の記録から消えないこと
    hook = fx.main / ".git" / "hooks" / "post-checkout"
    hook.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"sys.stderr.write('fatal: {PREP_SENTINEL}: Permission denied\\n')\n"
        "sys.exit(128)\n",
        encoding="utf-8",
    )
    hook.chmod(0o755)

    summary = fx.run(fx.scenario("a", done()))

    task = json.loads((fx.output / "task.json").read_text(encoding="utf-8"))
    before = task["batch"]["results"][0]["attempts"][0]["preparation_diagnostic"]
    # 準備の失敗の診断が付いた run であること（付いていない run を合格にしない）
    assert before is not None
    assert summary["attempts"][0]["preparation_diagnostic"] == before

    cleaned = mod.cleanup(fx.output)

    assert cleaned["retained"] == []
    assert not fx.output.exists()
    record_text = Path(cleaned["task_record"]).read_text(encoding="utf-8")
    assert json.loads(record_text)["summary"]["attempts"][0]["preparation_diagnostic"] == before
    assert PREP_SENTINEL not in record_text


# --- isolate と accept の隔離（#1099） ------------------------------------------------------------------------------


def tree_bytes(root: Path) -> dict[str, bytes]:
    """作業ツリーの全ファイル（ignore されたファイルを含む）の内容。.git は除く。"""
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(root).parts
    }


def current_branch(repo: Path) -> str | None:
    result = subprocess.run(["git", "-C", str(repo), "symbolic-ref", "-q", "HEAD"], capture_output=True, check=False)
    return os.fsdecode(result.stdout).strip() if result.returncode == 0 else None


def lock_reason(repo: Path, worktree: Path) -> str | None:
    """git worktree list --porcelain -z から worktree のロックの理由を読む（ロック無しは None）。"""
    raw = subprocess.check_output(["git", "-C", str(repo), "worktree", "list", "--porcelain", "-z"])
    for record in raw.split(b"\x00\x00"):
        fields = record.split(b"\x00")
        if os.fsencode(f"worktree {worktree}") not in fields:
            continue
        for field in fields:
            if field == b"locked":
                return ""
            if field.startswith(b"locked "):
                return os.fsdecode(field[len(b"locked ") :])
        return None
    return None


def external_refs(repo: Path) -> dict[str, str]:
    output = git(repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/agent-external/")
    return dict(line.split(" ", 1) for line in output.splitlines())


def test_accept_isolates_external_changes_and_imports_only_the_task(tmp_path: Path) -> None:
    fx = Fixture(tmp_path, "feat ure-é")
    fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]), fx.request(branch="feature"))
    feature = fx.feature
    # B への外部の commit 2 つ（1 つ目は別の branch との衝突の元になる）
    (feature / "src/a.py").write_text("a = 2\n", encoding="utf-8")
    git(feature, "add", "src/a.py")
    git(feature, "commit", "-qm", "external 1")
    (feature / "external.txt").write_text("external\n", encoding="utf-8")
    git(feature, "add", "external.txt")
    git(feature, "commit", "-qm", "external 2")
    external_tip = git(feature, "rev-parse", "HEAD")
    git(feature, "branch", "side", fx.revision)
    git(feature, "checkout", "-q", "side")
    (feature / "src/a.py").write_text("a = 3\n", encoding="utf-8")
    git(feature, "add", "src/a.py")
    git(feature, "commit", "-qm", "side")
    git(feature, "checkout", "-q", "feature")
    # 別の branch との衝突の merge を途中で止める（unmerged の index）
    merge = subprocess.run(["git", "-C", str(feature), "merge", "side"], capture_output=True, check=False)
    assert merge.returncode != 0
    assert git(feature, "ls-files", "-u")
    # 追跡ファイルの編集と、別の内容の git add（index と作業ツリーの食い違い）
    (feature / "docs/x.md").write_text("staged\n", encoding="utf-8")
    git(feature, "add", "docs/x.md")
    (feature / "docs/x.md").write_text("worktree\n", encoding="utf-8")
    # 名前に空白・改行・非 ASCII を含む未追跡ファイルと、ignore されたファイル
    untracked = "un tracked-é\nfile.txt"
    (feature / untracked).write_text("untracked\n", encoding="utf-8")
    (feature / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    (feature / "ignored.txt").write_text("ignored\n", encoding="utf-8")
    before_tree = tree_bytes(feature)
    before_index = git(feature, "ls-files", "-s")

    accepted = mod.accept(fx.output)

    isolated = Path(accepted["worktree"])
    assert isolated == feature.parent / f"{feature.name}-2"
    assert git(isolated, "rev-parse", "HEAD") == accepted["commit"]
    assert git(isolated, "rev-list", f"{fx.revision}..HEAD").splitlines() == [accepted["commit"]]
    # 外部の変更（ignore されたファイルを含む）は 1 バイトも変わらず、index もそのまま残る
    assert tree_bytes(feature) == before_tree
    assert git(feature, "ls-files", "-s") == before_index
    assert git(feature, "rev-parse", "HEAD") == external_tip
    assert current_branch(feature) is None
    assert lock_reason(fx.main, feature) is not None
    refs = external_refs(fx.main)
    assert any(ref.endswith("/branch") and commit == external_tip for ref, commit in refs.items())
    assert untracked in accepted["isolation"]["dirty_paths"]


def test_isolate_does_not_take_a_branch_checked_out_elsewhere(tmp_path: Path) -> None:
    fx = Fixture(tmp_path, "feat ure-é")
    fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]), fx.request(branch="feature"))
    feature = fx.feature
    (feature / "external.txt").write_text("external\n", encoding="utf-8")
    git(feature, "add", "external.txt")
    git(feature, "commit", "-qm", "external")
    git(feature, "checkout", "-q", "--detach")
    # <W の名前>-2 の名前で、A でない commit を checkout した別の worktree
    other = feature.parent / f"{feature.name}-2"
    git(fx.main, "worktree", "add", "-q", str(other), "feature")
    before_tip = git(fx.main, "rev-parse", "refs/heads/feature")
    before_heads = (git(feature, "rev-parse", "HEAD"), git(other, "rev-parse", "HEAD"))
    before_list = git(fx.main, "worktree", "list", "--porcelain")

    with pytest.raises(mod.AcceptRefused):
        mod.accept(fx.output)

    assert git(fx.main, "rev-parse", "refs/heads/feature") == before_tip
    assert (git(feature, "rev-parse", "HEAD"), git(other, "rev-parse", "HEAD")) == before_heads
    assert lock_reason(fx.main, feature) is None
    assert lock_reason(fx.main, other) is None
    assert external_refs(fx.main) == {}
    assert git(fx.main, "worktree", "list", "--porcelain") == before_list


def test_accept_does_not_touch_the_main_worktree(tmp_path: Path) -> None:
    fx = Fixture(tmp_path, "feat ure-é")
    fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]), fx.request(branch="feature"))
    task = fx.output / "task.json"
    record = json.loads(task.read_text(encoding="utf-8"))
    record["request"]["repository"] = str(fx.main)
    task.write_text(json.dumps(record), encoding="utf-8")
    # main worktree を「HEAD が A・branch が B・clean」（ずれの無い経路）にする。
    # B がほかの worktree で checkout されていることによる拒否で、0 の検査の外れを隠さない
    git(fx.feature, "checkout", "-q", "--detach")
    git(fx.main, "checkout", "-q", "feature")
    before_head = git(fx.main, "rev-parse", "HEAD")
    before_refs = git(fx.main, "for-each-ref", "refs/heads/")
    before_list = git(fx.main, "worktree", "list", "--porcelain")

    with pytest.raises(mod.AcceptRefused):
        mod.accept(fx.output)

    assert git(fx.main, "rev-parse", "HEAD") == before_head
    assert lock_reason(fx.main, fx.main) is None
    assert git(fx.main, "for-each-ref", "refs/heads/") == before_refs
    assert git(fx.main, "worktree", "list", "--porcelain") == before_list
    assert external_refs(fx.main) == {}


def test_isolate_refuses_the_default_branch(tmp_path: Path) -> None:
    fx = Fixture(tmp_path, "feat ure-é")
    fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]), fx.request(branch="feature"))
    task = fx.output / "task.json"
    record = json.loads(task.read_text(encoding="utf-8"))
    record["request"]["branch"] = "main"
    task.write_text(json.dumps(record), encoding="utf-8")
    # 動作環境どおり main worktree を detached にし、ローカルの main がどこにも checkout されていない状態にする
    git(fx.main, "checkout", "-q", "--detach")
    before_main = git(fx.main, "rev-parse", "refs/heads/main")

    with pytest.raises(mod.AcceptRefused):
        mod.accept(fx.output)

    assert git(fx.main, "rev-parse", "refs/heads/main") == before_main
    assert external_refs(fx.main) == {}


def test_accept_continues_after_the_worktree_was_removed(tmp_path: Path) -> None:
    fx = Fixture(tmp_path, "feat ure-é")
    fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]), fx.request(branch="feature"))
    feature = fx.feature
    (feature / "external.txt").write_text("external\n", encoding="utf-8")
    git(feature, "add", "external.txt")
    git(feature, "commit", "-qm", "external")
    external_tip = git(feature, "rev-parse", "HEAD")
    git(fx.main, "worktree", "remove", "--force", str(feature))

    accepted = mod.accept(fx.output)

    isolated = Path(accepted["worktree"])
    assert isolated == feature.parent / f"{feature.name}-2"
    assert git(isolated, "rev-parse", "HEAD") == accepted["commit"]
    assert git(isolated, "rev-list", f"{fx.revision}..HEAD").splitlines() == [accepted["commit"]]
    refs = external_refs(fx.main)
    assert any(ref.endswith("/branch") and commit == external_tip for ref, commit in refs.items())
    assert accepted["isolation"]["previous_removed"] is True


def test_accept_after_acceptance_moves_nothing(tmp_path: Path) -> None:
    fx = Fixture(tmp_path, "feat ure-é")
    fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]), fx.request(branch="feature"))
    first = mod.accept(fx.output)
    feature = fx.feature
    before_head = git(feature, "rev-parse", "HEAD")
    before_list = git(fx.main, "worktree", "list", "--porcelain")
    accept_file = fx.output / "accept.json"
    before_accept = accept_file.read_text(encoding="utf-8")

    with pytest.raises(mod.AcceptRefused):
        mod.accept(fx.output)

    assert git(feature, "rev-parse", "HEAD") == before_head == first["commit"]
    assert current_branch(feature) == "refs/heads/feature"
    assert lock_reason(fx.main, feature) is None
    assert git(fx.main, "worktree", "list", "--porcelain") == before_list
    assert accept_file.read_text(encoding="utf-8") == before_accept


def test_accept_records_an_import_whose_accept_json_failed_to_save(
    fx: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # accept.json の保存だけが失敗すると、やり直しで拒否が記録され、cleanup が試行を消していた
    fx.run(fx.scenario("a", done(None, ["src/a.py"]), steps=[WRITE_A]), fx.request(branch="feature"))
    write_json_atomic = mod._write_json_atomic

    def fail_accept_json(path: Path, payload: object) -> None:
        if path.name == "accept.json":
            raise OSError(errno.ENOSPC, "no space left on device")
        write_json_atomic(path, payload)

    with monkeypatch.context() as patch:
        patch.setattr(mod, "_write_json_atomic", fail_accept_json)
        with pytest.raises(OSError):
            mod.accept(fx.output)
    imported = git(fx.feature, "rev-parse", "HEAD")
    assert imported != fx.revision

    with pytest.raises(mod.TaskInputError):
        mod.cleanup(fx.output)
    assert (fx.output / "task.json").is_file()

    accepted = mod.accept(fx.output)

    assert accepted["state"] == "accepted"
    assert accepted["commit"] == imported
    assert accepted["worktree"] == str(fx.feature)
    assert current_branch(fx.feature) == "refs/heads/feature"
    assert lock_reason(fx.main, fx.feature) is None
    assert external_refs(fx.main) == {}
    cleaned = mod.cleanup(fx.output)
    record = json.loads(Path(cleaned["task_record"]).read_text(encoding="utf-8"))
    assert record["accept"]["state"] == "accepted"
    assert record["accept"]["commit"] == imported


def test_isolate_session_keeps_the_commits_this_run_accepted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fx = Fixture(tmp_path, "feat ure-é")
    session = tmp_path / "agents" / "issue-1099-implement.session"
    session.mkdir(parents=True)
    spec = tmp_path / "spec.md"
    plan = tmp_path / "plan.md"
    spec.write_text("# Spec\n", encoding="utf-8")
    plan.write_text("# Plan\n", encoding="utf-8")
    (session / "plan.json").write_text(
        json.dumps(
            {
                "repository": "usaturn/agent-workspace",
                "issue": 1099,
                "worktree": str(fx.feature),
                "branch": "feature",
                "spec": str(spec),
                "plan": str(plan),
                "base": fx.revision,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    # 2 つの Task を順に run・accept・cleanup する（TASK_RECORD は実装セッションの直下に残る）
    for number, (path, content) in enumerate((("src/a.py", "a = 2\n"), ("docs/x.md", "x2\n")), start=1):
        run_dir = session / f"task-{number}-attempt-1"
        request = fx.request(
            revision=git(fx.feature, "rev-parse", "HEAD"),
            task=f"Task {number}: {path} を直す",
            allowed_files=[path],
            branch="feature",
        )
        agent = fx.scenario(
            f"a{number}", done(files=[path]), steps=[{"kind": "write", "path": path, "content": content}, COMMIT]
        )
        mod.run(fx.config(agent), request, run_dir, adapter_loader=FakeAdapter())
        mod.accept(run_dir)
        mod.cleanup(run_dir)
    before_head = git(fx.feature, "rev-parse", "HEAD")
    before_branch = current_branch(fx.feature)
    before_list = git(fx.main, "worktree", "list", "--porcelain")

    code = mod.main(["isolate", "--implement-session", str(session), "--git-root", str(fx.main)])

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    # 採用した SHA は取り込んだ 2 つの commit の先端。base のままだとこの run の commit を外部として外してしまう
    assert payload["adopted"] == before_head
    assert payload["isolated"] is False
    assert payload["worktree"] == str(fx.feature)
    assert git(fx.feature, "rev-parse", "HEAD") == before_head
    assert current_branch(fx.feature) == before_branch
    assert external_refs(fx.main) == {}
    assert git(fx.main, "worktree", "list", "--porcelain") == before_list


def test_accept_does_not_overwrite_an_ignored_file_placed_before_the_merge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """検査の後・merge の前に Task の新しいパスへ置かれた ignore されたファイルを上書きせず、
    隔離して取り込む（#1135）。
    """
    fx = Fixture(tmp_path)
    new = "src/new/p q é.py"
    fx.run(
        fx.scenario("a", done(files=[new]), steps=[{"kind": "write", "path": new, "content": "task\n"}, COMMIT]),
        fx.request(branch="feature"),
    )
    feature = fx.feature
    exclude = Path(git(feature, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "info" / "exclude"
    original = mod.worktree_isolation.isolate
    observed: list[bool] = []

    def isolate_then_place(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = original(*args, **kwargs)
        observed.append(result["isolated"])
        if len(observed) == 1:
            # 最初の観測の後・merge の前に、別セッションが Task の新しいパスに ignore されたファイルを置く
            (feature / new).parent.mkdir(parents=True, exist_ok=True)
            (feature / new).write_bytes(b"external\n")
            exclude.parent.mkdir(parents=True, exist_ok=True)
            with exclude.open("a", encoding="utf-8") as stream:
                stream.write(f"/{new}\n")
        return result

    monkeypatch.setattr(mod.worktree_isolation, "isolate", isolate_then_place)

    accepted = mod.accept(fx.output)

    assert observed == [False, True]
    assert (feature / new).read_bytes() == b"external\n"
    assert git(feature, "rev-parse", "HEAD") == fx.revision
    isolated = Path(accepted["worktree"])
    assert isolated == feature.parent / f"{feature.name}-2"
    assert git(isolated, "rev-parse", "HEAD") == accepted["commit"]
    assert (isolated / new).read_bytes() == b"task\n"
    assert new in accepted["isolation"]["overlapping_paths"]


def test_accept_leaves_readable_records_after_isolating_for_an_undecodable_name(
    fx: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """W に UTF-8 として読めない名前の未追跡ファイルがあっても、隔離の後に結果と記録を残し、
    次の手順（accept のやり直し・cleanup・TASK_RECORD の読み取り）が読める（#1145）。
    """
    fx.run(fx.scenario("a", done(), steps=[WRITE_A, COMMIT]), fx.request(branch="feature"))
    (fx.feature / os.fsdecode(b"stray-\xff.txt")).write_bytes(b"external\n")

    assert mod.main(["accept", "--run-dir", str(fx.output)]) == 0
    accepted = json.loads(capsys.readouterr().out)

    # 隔離が状態を動かした（W は detach・ロック済み）うえで、Task の commit を D に取り込んでいる
    assert accepted["isolation"]["isolated"] is True
    assert current_branch(fx.feature) is None
    assert lock_reason(fx.main, fx.feature) is not None
    assert git(Path(accepted["worktree"]), "rev-parse", "HEAD") == accepted["commit"]
    assert list(fx.tmp.glob("isolation-*.json"))
    # 残した記録を今の読み手が読める（読めなければ終了コード 2）
    assert mod.main(["accept", "--run-dir", str(fx.output)]) == 1
    capsys.readouterr()
    assert mod.main(["cleanup", "--run-dir", str(fx.output)]) != 2
    mod.TaskRecord.model_validate_json(mod.task_record_path(fx.output).read_bytes())


def test_accept_refuses_a_case_that_passes_before_the_implementation(fx: Fixture) -> None:
    # 実装の前でも通るケース（test_always）と RED になるケース（test_value）を同じファイルに足し、
    # 司令塔が両方を RED として申告した形。申告漏れの検査ではなく RED の判定で拒否されることを確かめる
    test_file = "tests/test_a.py"
    test_source = (
        "from pathlib import Path\n\n\n"
        "def read() -> str:\n"
        "    return Path(__file__).resolve().parents[1].joinpath('src/a.py').read_text(encoding='utf-8')\n\n\n"
        "def test_value() -> None:\n"
        "    assert read() == 'a = 2\\n'\n\n\n"
        "def test_always() -> None:\n"
        "    assert read()\n"
    )
    agent = fx.scenario(
        "a",
        done(files=["src/a.py", test_file]),
        steps=[WRITE_A, {"kind": "write", "path": test_file, "content": test_source}, COMMIT],
    )
    cases = [f"{test_file}::test_value", f"{test_file}::test_always"]
    red = {
        "pytest": {
            "argv": [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", "."],
            "tests": [test_file],
            "cases": cases,
        }
    }
    fx.run(agent, fx.request(allowed_files=["src/a.py", "tests/"], red=red))

    with pytest.raises(mod.AcceptRefused):
        mod.accept(fx.output)

    assert git(fx.feature, "rev-parse", "HEAD") == fx.revision
    refused = json.loads((fx.output / "accept.json").read_text(encoding="utf-8"))
    assert refused["state"] == "refused"
    result = refused["red"]
    assert result["state"] == "refused"
    assert result["undeclared"] == []
    confirmed = {case["nodeid"]: case["confirmed"] for case in result["cases"]}
    assert confirmed == {cases[0]: True, cases[1]: False}


def test_accept_refuses_devcontainer_test_without_red_check(fx: Fixture) -> None:
    test_file = ".devcontainer/test-foo.bash"
    agent = fx.scenario(
        "a",
        done(files=["src/a.py", test_file]),
        steps=[
            WRITE_A,
            {"kind": "write", "path": test_file, "content": "#!/usr/bin/env bash\ntest -f src/a.py\n"},
            COMMIT,
        ],
    )
    fx.run(agent, fx.request(allowed_files=["src/a.py", ".devcontainer/"]))

    with pytest.raises(mod.AcceptRefused):
        mod.accept(fx.output)

    assert git(fx.feature, "rev-parse", "HEAD") == fx.revision
    refused = json.loads((fx.output / "accept.json").read_text(encoding="utf-8"))
    assert test_file in refused["red"]["test_like"]


def test_accept_does_not_pass_controller_environment_to_pytest(fx: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ISSUE1096_FAKE_TOKEN", "fake-not-a-secret")
    monkeypatch.setenv("ISSUE1096_UNLISTED", "x")
    monkeypatch.setenv("UV_INDEX_ISSUE1096_PASSWORD", "fake-not-a-secret")
    monkeypatch.setenv("UV_INDEX_URL", "https://user:fake-not-a-secret@example.invalid/simple")
    test_file = "tests/test_a.py"
    test_source = (
        "import os\n"
        "from pathlib import Path\n\n\n"
        "def test_value() -> None:\n"
        "    source = Path(__file__).resolve().parents[1] / 'src/a.py'\n"
        "    assert source.read_text(encoding='utf-8') == 'a = 2\\n'\n"
        "    assert os.getenv('ISSUE1096_FAKE_TOKEN') is None\n"
        "    assert os.getenv('ISSUE1096_UNLISTED') is None\n"
        "    assert os.getenv('UV_INDEX_ISSUE1096_PASSWORD') is None\n"
        "    assert os.getenv('UV_INDEX_URL') is None\n"
    )
    agent = fx.scenario(
        "a",
        done(files=["src/a.py", test_file]),
        steps=[WRITE_A, {"kind": "write", "path": test_file, "content": test_source}, COMMIT],
    )
    red = {
        "pytest": {
            "argv": [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", "."],
            "tests": [test_file],
            "cases": [f"{test_file}::test_value"],
        }
    }
    fx.run(agent, fx.request(allowed_files=["src/a.py", "tests/"], red=red))

    accepted = mod.accept(fx.output)

    assert accepted["red"]["state"] == "confirmed"
    assert git(fx.feature, "rev-parse", "HEAD") == accepted["commit"]
