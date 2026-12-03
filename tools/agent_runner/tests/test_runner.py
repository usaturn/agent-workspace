"""Workflow behavior against real disposable Git checkouts and fake Python CLIs."""

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Generator, Iterable, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from tools.agent_runner import diagnostics, environ, runner, workspace
from tools.agent_runner.adapters import AdapterContext, AdapterOutcome, Capabilities, LaunchSpec
from tools.agent_runner.config import ConfigError, check_depth
from tools.agent_runner.models import (
    Agent,
    Assignment,
    CollectionDiagnostic,
    Config,
    Identity,
    PreparationDiagnostic,
    Receipt,
    Role,
    State,
    Workflow,
)
from tools.agent_runner.process import ProcessResult
from tools.agent_runner.runner import RunnerError, run_workflow
from tools.agent_runner.tests.test_process import alive

pytest_plugins = ("tools.test_support.plugin",)
# Only fake agents are launched here; drop AGENT_RUNNER_DEPTH inside each test so a runner agent can run them
pytestmark = pytest.mark.usefixtures("outside_runner")

# Removing receipt validation, cancellation checks, environment filtering, or the
# workflow semaphore must break these consumer-visible assertions.
_SCRIPT = """
import json, os, pathlib, sys, time
incoming = json.loads(sys.stdin.read())
request = incoming['request']
options = incoming['options']
if options.get('marker'):
    pathlib.Path(options['marker']).write_text(str(time.monotonic()))
token = os.environ.get('SERVICE_TOKEN', 'no-token')
_export_file = pathlib.Path(sys.argv[1]).parent.joinpath('export.json')
if options.get('export_fifo'):
    os.mkfifo(_export_file)
elif options.get('devin_export') is not None:
    _export_file.write_text(options['devin_export'].replace('$TOKEN', token), encoding='utf-8')
time.sleep(options.get('sleep', 0))
print(os.environ.get('SERVICE_TOKEN', 'no-token'))
print(os.environ.get('Extra_Password', 'no-password'), file=sys.stderr)
payload = options.get('payload', {'prompt': request['prompt'], 'depth': os.environ.get('AGENT_RUNNER_DEPTH'),
    'ambient': os.environ.get('UNCONFIGURED_SECRET'), 'git': os.environ.get('GIT_DIR'),
    'skills': incoming['skills'], 'sources': incoming['sources'], 'path': os.environ.get('PATH')})
receipt = {key: request[key] for key in ('schema_version', 'run_id', 'request_id', 'agent_id', 'role')}
receipt.update(status=options.get('status', 'success'), payload=payload)
receipt.update(options.get('receipt_changes', {}))
if not options.get('missing'):
    pathlib.Path(sys.argv[1]).write_text(options.get('raw', json.dumps(receipt)))
sys.exit(options.get('exit', 0))
"""


class FakeAdapter:
    capabilities = Capabilities()

    def __init__(
        self,
        options: dict[str, dict[str, object]] | None = None,
        *,
        env: dict[str, str] | None = None,
        outcome_state: State | None = None,
        reported_state: State | None = None,
        identity: Identity | None = None,
        denied_tools: list[str] | None = None,
        collection_diagnostic: CollectionDiagnostic | None = None,
    ) -> None:
        self.options = options or {}
        self.env = env or {}
        self.outcome_state: State | None = outcome_state
        self.reported_state: State | None = reported_state
        self.identity = identity or Identity()
        self.denied_tools: list[str] = denied_tools or []
        self.collection_diagnostic = collection_diagnostic

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        return LaunchSpec(
            argv=(*context.agent.command, str(context.receipt_path)),
            stdin=json.dumps(
                {
                    "request": context.request.model_dump(mode="json"),
                    "options": self.options.get(context.request.agent_id, {}),
                    "skills": context.role.skills,
                    "sources": context.agent.skill_sources,
                }
            ).encode(),
            env=self.env,
        )

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        receipt = (
            Receipt.model_validate_json(context.receipt_path.read_bytes()) if context.receipt_path.exists() else None
        )
        return AdapterOutcome(
            receipt,
            self.identity,
            self.outcome_state,
            self.reported_state,
            denied_tools=self.denied_tools,
            collection_diagnostic=self.collection_diagnostic,
        )


@contextlib.contextmanager
def set_when(event: threading.Event, ready: Callable[[], bool]) -> Generator[None]:
    """Set event from a watcher thread once ready() holds inside the with block.

    Interruption tests key cancellation to an observed point of the run, not to
    a timer started before run_workflow: preparation before the slot and inside
    the role deadline both stretch on a loaded host (#694). The event is never
    set if ready() does not hold before the block ends.
    """
    finished = threading.Event()

    def watch() -> None:
        while not finished.wait(0.01):
            if ready():
                event.set()
                return

    watcher = threading.Thread(target=watch)
    watcher.start()
    try:
        yield
    finally:
        finished.set()
        watcher.join()


def written(paths: Iterable[Path]) -> int:
    """Count files whose content has been written (a single small write)."""
    return sum(path.stat().st_size > 0 for path in paths)


@contextlib.contextmanager
def exit_times(pids: Callable[[], Iterable[int]]) -> Generator[dict[int, float]]:
    """Record when each pid from pids() is first seen not alive inside the with block.

    A stop is observed from outside rather than recorded by the stopped process:
    work a process does after SIGTERM must finish within the runner's fixed grace
    before SIGKILL, which a loaded host stretches (#694). A last sweep after the
    block records processes that stopped just before it ended.
    """
    times: dict[int, float] = {}
    finished = threading.Event()

    def watch() -> None:
        while True:
            done = finished.wait(0.01)
            for pid in pids():
                if pid not in times and not alive(pid):
                    times[pid] = time.monotonic()
            if done:
                return

    watcher = threading.Thread(target=watch)
    watcher.start()
    try:
        yield times
    finally:
        finished.set()
        watcher.join()


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (
        ["init", "-q"],
        ["config", "user.email", "test@example.invalid"],
        ["config", "user.name", "Test"],
    ):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    (repo / "tracked.txt").write_text("original")
    subprocess.run(["git", "-C", str(repo), "add", "tracked.txt"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "fixture"], check=True, capture_output=True)
    return repo


def configuration(
    agents: list[str] | None = None,
    fallback: list[str] | None = None,
    *,
    deadline: float = 5.0,
) -> Config:
    return Config(
        agents={
            name: Agent(runtime="pi", command=[sys.executable, "-c", _SCRIPT], model=name, skill_sources=["source"])
            for name in ("a", "b", "c")
        },
        roles={
            "inspect": Role.model_validate(
                {"writes": False, "skills": ["review"], "deadline_seconds": deadline, "result_shape": "json"}
            )
        },
        workflows={
            "audit": Workflow(assignments={"inspect": Assignment(agents=agents or ["a"], fallback=fallback or [])})
        },
    )


_PI_WITHOUT_USAGE = """
import json, sys
sys.stdin.read()
message = {"role": "assistant", "model": "m", "content": [], "stopReason": "stop"}
print(json.dumps({"type": "message_end", "message": message}))
print(json.dumps({"type": "agent_end", "messages": [message]}))
print(json.dumps({"type": "agent_settled", "aborted": False}))
"""


_PI_UNFINISHED_MESSAGE = """
import json, sys
sys.stdin.read()
usage = {"input": 10, "output": 4, "cacheRead": 2, "cacheWrite": 3}
message = {"role": "assistant", "model": "m", "content": []}
print(json.dumps({"type": "message_end", "message": {**message, "usage": usage}}))
print(json.dumps({"type": "turn_start"}))
print('{"type": "message_start", "message": {"role": "assist')
"""


_PI_COMPLETED_TURN = """
import json, sys
sys.stdin.read()
message = {
    "role": "assistant", "model": "m", "content": '{"status": "success"}', "stopReason": "stop",
    "usage": {"input": 10, "output": 4, "cacheRead": 2, "cacheWrite": 3},
}
print(json.dumps({"type": "turn_start"}))
print(json.dumps({"type": "message_end", "message": message}))
print(json.dumps({"type": "turn_end"}))
"""

_PI_FAILED_MESSAGE = (
    _PI_COMPLETED_TURN
    + """
failed = {**message, "content": [], "stopReason": "error", "usage": dict.fromkeys(message["usage"], 0)}
print(json.dumps({"type": "turn_start"}))
print(json.dumps({"type": "message_end", "message": failed}))
print(json.dumps({"type": "turn_end"}))
print(json.dumps({"type": "agent_end", "messages": [message, failed]}))
print(json.dumps({"type": "agent_settled", "aborted": False}))
"""
)

_PI_COMPACTION = (
    _PI_COMPLETED_TURN
    + """
print(json.dumps({"type": "agent_end", "messages": [message]}))
print(json.dumps({"type": "compaction_start", "reason": "threshold"}))
print(json.dumps({
    "type": "compaction_end", "reason": "threshold", "aborted": False, "willRetry": False,
    "result": {"usage": {"input": 50, "output": 7, "cacheRead": 0, "cacheWrite": 0}},
}))
print(json.dumps({"type": "agent_settled", "aborted": False}))
"""
)


_PI_CACHE_WARM = (
    _PI_COMPLETED_TURN
    + """
print(json.dumps({
    "type": "entry_appended",
    "entry": {
        "type": "usage", "id": "u1", "parentId": None, "timestamp": "2026-01-01T00:00:00.000Z",
        "kind": "cache_warm", "provider": "p", "model": "m",
        "usage": {"input": 0, "output": 1, "cacheRead": 50000, "cacheWrite": 0, "totalTokens": 50001},
    },
}))
print(json.dumps({"type": "agent_end", "messages": [message]}))
print(json.dumps({"type": "agent_settled", "aborted": False}))
"""
)


_PI_ZERO_USAGE = """
import json, sys
sys.stdin.read()
message = {
    "role": "assistant", "model": "m", "stopReason": "stop",
    "content": [{"type": "text", "text": '{"status": "success"}'}],
    "usage": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "totalTokens": 0},
}
print(json.dumps({"type": "session", "id": "s"}))
print(json.dumps({"type": "agent_start"}))
print(json.dumps({"type": "turn_start"}))
print(json.dumps({"type": "message_start", "message": {**message, "content": [], "stopReason": "pending"}}))
print(json.dumps({"type": "message_end", "message": message}))
print(json.dumps({"type": "turn_end", "message": message, "toolResults": []}))
print(json.dumps({"type": "agent_end", "messages": [message]}))
print(json.dumps({"type": "agent_settled", "aborted": False}))
"""


@pytest.mark.parametrize(
    "script",
    [_PI_WITHOUT_USAGE, _PI_UNFINISHED_MESSAGE, _PI_FAILED_MESSAGE, _PI_COMPACTION, _PI_CACHE_WARM, _PI_ZERO_USAGE],
    ids=["no-usage", "unfinished-message", "failed-message", "compaction", "cache-warm", "zero-usage"],
)
def test_attempt_without_token_output_is_unmeasured_not_zero(
    repository: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], script: str
) -> None:
    from tools.agent_runner.adapters.pi import ADAPTER as PI

    config = configuration()
    config.agents["a"] = config.agents["a"].model_copy(update={"command": [sys.executable, "-c", script]})
    batch = run_workflow(
        config, "audit", "prompt", repository, output_dir=tmp_path / "run", adapter_loader=lambda _: PI
    )

    usage = batch.results[0].attempts[-1].token_usage
    assert usage is not None
    assert usage.unmeasured_reason == "not_reported"
    assert (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens, usage.cache_write_tokens) == (
        None,
        None,
        None,
        None,
    )

    from tools.agent_runner import token_stats

    result = tmp_path / "batch.json"
    result.write_text(batch.model_dump_json(), encoding="utf-8")
    assert token_stats.main(["--stage", "review", str(result)]) == 0
    stage = json.loads(capsys.readouterr().out)["stages"][0]
    assert (stage["attempts"], stage["measured"], stage["unmeasured"]["not_reported"]) == (1, 0, 1)
    assert stage["input_tokens"] == {"sum": None, "n": 0}
    assert stage["output_tokens"] == {"sum": None, "n": 0}


def test_unavailable_registered_checkout_does_not_prevent_cli_run(repository: Path, tmp_path: Path) -> None:
    external = workspace.create_worktree(repository, "HEAD", tmp_path / "unavailable")
    gitfile = external / ".git"
    original = gitfile.read_bytes()
    gitfile.write_text(f"gitdir: {tmp_path / 'missing-gitdir'}\n")
    try:
        batch = run_workflow(
            configuration(),
            "audit",
            "literal prompt",
            repository,
            output_dir=tmp_path / "run",
            adapter_loader=lambda _: FakeAdapter(),
        )
        assert batch.state == "success"
        assert batch.outside_changes == [str(external)]
    finally:
        gitfile.write_bytes(original)


def test_success_has_verified_receipt_paths_and_observed_identity(repository: Path, tmp_path: Path) -> None:
    prompt = 'a quote " and a backtick `\nsecond line\n'
    batch = run_workflow(
        configuration(),
        "audit",
        prompt,
        repository,
        output_dir=tmp_path / "run",
        adapter_loader=lambda _: FakeAdapter(identity=Identity(model="observed")),
    )
    assert batch.state == "success"
    attempt = batch.results[0].attempts[0]
    assert attempt.identity.model == "observed"
    assert attempt.identity.provider is None
    payload = cast(dict[str, object], attempt.payload)
    assert prompt in str(payload["prompt"])


@pytest.mark.parametrize(
    ("options", "state"),
    [
        ({"missing": True}, "missing_result"),
        ({"receipt_changes": {"run_id": "old"}}, "invalid_result"),
        ({"payload": {}}, "invalid_result"),
        ({"exit": 7}, "response_failed"),
        # A CLI receipt cannot claim a state that only the runner determines.
        ({"status": "self"}, "invalid_result"),
    ],
)
def test_exit_zero_is_not_a_substitute_for_valid_receipt(
    repository: Path,
    options: dict[str, object],
    state: str,
) -> None:
    batch = run_workflow(
        configuration(), "audit", "prompt", repository, adapter_loader=lambda _: FakeAdapter({"a": options})
    )
    assert batch.state == "failed"
    assert batch.results[0].state == state
    assert batch.results[0].attempts[0].identity.model is None


def test_adapter_success_cannot_bypass_missing_receipt(repository: Path) -> None:
    batch = run_workflow(
        configuration(),
        "audit",
        "prompt",
        repository,
        adapter_loader=lambda _: FakeAdapter({"a": {"missing": True}}, outcome_state="success"),
    )
    assert batch.results[0].state == "missing_result"


def test_partial_success_and_independent_worktrees(repository: Path) -> None:
    batch = run_workflow(
        configuration(["a", "b"]),
        "audit",
        "prompt",
        repository,
        adapter_loader=lambda _: FakeAdapter({"a": {"missing": True}}),
    )
    assert batch.state == "partial_success"
    assert [result.state for result in batch.results] == ["missing_result", "success"]
    assert len({result.request_id for result in batch.results}) == 2
    assert len({result.attempts[0].work_dir for result in batch.results}) == 2


def test_only_explicit_fallback_is_tried_in_order(repository: Path) -> None:
    fake = FakeAdapter({"a": {"missing": True}, "b": {"exit": 2}})
    batch = run_workflow(
        configuration(fallback=["b", "c"]), "audit", "prompt", repository, adapter_loader=lambda _: fake
    )
    assert batch.state == "success"
    assert batch.assignments == {"inspect": ["a"]}
    assert batch.results[0].actual_agent == "c"
    assert [attempt.agent_id for attempt in batch.results[0].attempts] == ["a", "b", "c"]
    alone = run_workflow(configuration(), "audit", "prompt", repository, adapter_loader=lambda _: fake)
    assert [attempt.agent_id for attempt in alone.results[0].attempts] == ["a"]


def test_reported_state_survives_replacement_without_affecting_fallback(repository: Path) -> None:
    # Losing either an adapter's earlier classification or the receipt state
    # during exit handling must remain visible even when fallback succeeds.
    config = configuration(fallback=["b", "c"])
    config.agents["b"].runtime = config.agents["c"].runtime = "codex"
    original = FakeAdapter(
        {"a": {"exit": 7}}, outcome_state="response_failed", reported_state="awaiting_authentication"
    )
    batch = run_workflow(
        config,
        "audit",
        "prompt",
        repository,
        adapter_loader=lambda runtime: original if runtime == "pi" else FakeAdapter({"b": {"exit": 7}}),
    )
    result = batch.results[0]
    replaced_by_adapter, replaced_by_runner, recovered = result.attempts
    assert replaced_by_adapter.state == "response_failed"
    assert replaced_by_adapter.reported_state == "awaiting_authentication"
    assert replaced_by_runner.state == "response_failed" and replaced_by_runner.exit_code == 7
    assert replaced_by_runner.reported_state == "success"
    assert recovered.state == "success" and recovered.reported_state == "success"
    assert (batch.state, result.actual_agent) == ("success", "c")


def test_denied_tools_are_kept_in_the_attempt_record(repository: Path) -> None:
    batch = run_workflow(
        configuration(),
        "audit",
        "prompt",
        repository,
        adapter_loader=lambda _: FakeAdapter(denied_tools=["Bash"]),
    )
    assert batch.results[0].attempts[0].denied_tools == ["Bash"]


def test_unvalidated_collection_diagnostic_is_dropped(repository: Path) -> None:
    # アダプタが検証を通らない診断インスタンスを返しても、その値は記録へ残らない。
    # 診断だけを落とし、既存の受理状態は変えない。
    canary = "diagnostic-value-" + uuid.uuid4().hex
    corrupt = CollectionDiagnostic(reason=None, terminal="success").model_copy(update={"reason": canary})
    batch = run_workflow(
        configuration(),
        "audit",
        "prompt",
        repository,
        adapter_loader=lambda _: FakeAdapter(collection_diagnostic=corrupt),
    )
    attempt = batch.results[0].attempts[0]
    assert attempt.state == "success"
    assert attempt.collection_diagnostic is None
    assert canary not in batch.model_dump_json()


def _ok_flag(payload: object) -> bool:
    return isinstance(payload, dict) and cast(dict[str, object], payload).get("ok") is True


def test_payload_check_refusal_is_invalid_result_and_tries_fallback(repository: Path) -> None:
    fake = FakeAdapter(
        {"a": {"payload": {"ok": False, "note": "check-input"}}, "b": {"payload": {"ok": True}}},
        identity=Identity(model="observed"),
    )
    batch = run_workflow(
        configuration(fallback=["b"]),
        "audit",
        "prompt",
        repository,
        adapter_loader=lambda _: fake,
        payload_check=_ok_flag,
    )
    result = batch.results[0]
    assert [(attempt.agent_id, attempt.state) for attempt in result.attempts] == [
        ("a", "invalid_result"),
        ("b", "success"),
    ]
    assert (batch.state, result.actual_agent) == ("success", "b")
    refused = result.attempts[0]
    assert refused.payload is None and refused.identity.model == "observed"
    # The refused payload does not reach the result.
    assert "check-input" not in batch.model_dump_json()
    alone = run_workflow(
        configuration(), "audit", "prompt", repository, adapter_loader=lambda _: fake, payload_check=_ok_flag
    )
    assert (alone.state, alone.results[0].state) == ("failed", "invalid_result")


def test_self_has_no_process_or_worktree(repository: Path) -> None:
    batch = run_workflow(configuration(["self"]), "audit", "prompt", repository)
    assert batch.state == "self"
    assert batch.assignments == {"inspect": ["self"]}
    assert batch.results[0].state == "self"
    assert not list(batch.artifact_dir.rglob("worktree"))


def test_role_deadline_covers_fallback_attempts(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    deadline = 4.0
    now = 0.0
    budgets: list[tuple[str, float]] = []

    # Replace only runner's clock: asyncio and real process teardown keep real time.
    monkeypatch.setattr(runner, "time", SimpleNamespace(monotonic=lambda: now))

    async def prepare(
        repository: Path,
        commit: str,
        destination: Path,
        *,
        deadline_seconds: float,
        cancel: threading.Event,
        stdout_path: Path,
        stderr_path: Path,
        secrets: tuple[str, ...] = (),
        common_dir: Path | None = None,
        extra_env: Mapping[str, str] = {},
    ) -> ProcessResult:
        nonlocal now
        budgets.append(("prepare", deadline_seconds))
        destination.mkdir()
        stdout_path.write_bytes(b"")
        stderr_path.write_bytes(b"")
        now += deadline / 8
        return ProcessResult(None, 0, True, deadline / 8)

    async def execute(
        spec: LaunchSpec,
        *,
        cwd: Path,
        env: dict[str, str],
        deadline_seconds: float,
        stdout_path: Path,
        stderr_path: Path,
        cancel: threading.Event,
        secrets: tuple[str, ...] = (),
    ) -> ProcessResult:
        nonlocal now
        agent = json.loads(spec.stdin)["request"]["agent_id"]
        budgets.append((agent, deadline_seconds))
        stdout_path.write_bytes(b"")
        stderr_path.write_bytes(b"")
        # a exits without a receipt; b consumes the remaining shared budget.
        elapsed = deadline / 4 if agent == "a" else deadline_seconds
        now += elapsed
        return ProcessResult(None if agent == "a" else "timed_out", 0, True, elapsed)

    monkeypatch.setattr(runner, "prepare_worktree", prepare)
    monkeypatch.setattr(runner, "execute", execute)
    batch = run_workflow(
        configuration(fallback=["b", "c"], deadline=deadline),
        "audit",
        "prompt",
        repository,
        output_dir=tmp_path / "artifacts",
        adapter_loader=lambda _: FakeAdapter({"a": {"missing": True}}),
    )
    result = batch.results[0]
    assert result.state == "timed_out"
    assert [(attempt.agent_id, attempt.state) for attempt in result.attempts] == [
        ("a", "missing_result"),
        ("b", "timed_out"),
    ]
    assert budgets == [
        ("prepare", deadline),
        ("a", deadline * 7 / 8),
        ("prepare", deadline * 5 / 8),
        ("b", deadline / 2),
    ]
    assert batch.elapsed_seconds == deadline


def test_cancel_during_run_prevents_fallback(repository: Path, tmp_path: Path) -> None:
    cancel = threading.Event()
    started = tmp_path / "a-started"
    with set_when(cancel, lambda: written(tmp_path.glob(started.name)) == 1):
        batch = run_workflow(
            configuration(fallback=["b"]),
            "audit",
            "prompt",
            repository,
            cancel=cancel,
            adapter_loader=lambda _: FakeAdapter({"a": {"sleep": 60, "marker": str(started)}}),
        )
    assert batch.results[0].state == "interrupted"
    assert len(batch.results[0].attempts) == 1
    assert batch.results[0].attempts[0].stop_confirmed


def test_unconfirmed_stop_blocks_success_and_fallback(repository: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Independent stop evidence is the only patched seam: execution and artifacts remain real.
    def no_stop(_: object) -> bool:
        return False

    monkeypatch.setattr("tools.agent_runner.process._stop_confirmed", no_stop)
    batch = run_workflow(
        configuration(fallback=["b"]), "audit", "prompt", repository, adapter_loader=lambda _: FakeAdapter()
    )
    result = batch.results[0]
    assert result.state != "success"
    assert len(result.attempts) == 1
    assert not result.attempts[0].stop_confirmed
    assert result.attempts[0].work_dir is not None and result.attempts[0].work_dir.exists()


def test_only_allowlisted_environment_and_redacted_results(
    repository: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SERVICE_TOKEN", "token-value")
    monkeypatch.setenv("UNCONFIGURED_SECRET", "ambient-value")
    monkeypatch.setenv("GIT_DIR", "/bogus-ambient-git")
    # The same ambient values are the exec environment commands inherit from.
    monkeypatch.setattr(
        environ,
        "_literal",
        environ.literal_environ()
        | {"SERVICE_TOKEN": "token-value", "UNCONFIGURED_SECRET": "ambient-value", "GIT_DIR": "/bogus-ambient-git"},
    )
    cfg = configuration()
    cfg.agents["a"].env = ["SERVICE_TOKEN", "GIT_DIR"]
    fake = FakeAdapter(
        {"a": {"payload": {"nested": ["token-value", {"x": "password-value"}]}}},
        env={"AGENT_RUNNER_DEPTH": "0", "Extra_Password": "password-value"},
        identity=Identity(model="token-value", skill_versions={"version": "password-value"}),
    )
    batch = run_workflow(cfg, "audit", "prompt", repository, adapter_loader=lambda _: fake)
    serialized = batch.model_dump_json()
    assert "token-value" not in serialized and "password-value" not in serialized
    attempt = batch.results[0].attempts[0]
    assert attempt.stdout_path is not None and "token-value" not in attempt.stdout_path.read_text()
    assert attempt.stderr_path is not None and "password-value" not in attempt.stderr_path.read_text()
    assert attempt.request_path is not None and "password-value" not in attempt.request_path.read_text()
    environment = run_workflow(
        cfg, "audit", "prompt", repository, adapter_loader=lambda _: FakeAdapter(env={"AGENT_RUNNER_DEPTH": "0"})
    )
    payload = cast(dict[str, object], environment.results[0].attempts[0].payload)
    assert payload["ambient"] is None and payload["git"] is None
    # The adapter asked for depth 0, but a controller's child is always at depth 1.
    assert payload["depth"] == "1"


def test_runner_venv_bin_is_not_inherited_on_path(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # uv run --project <parent>/tools/devenv puts the runner's venv bin first on PATH;
    # an agent must not inherit it, or `uv run --no-sync` in a .venv-less worktree
    # silently runs the parent's pytest/ruff/pyright (#1112).
    venv = tmp_path / "runner-venv"
    venv_bin = str(venv / "bin")
    kept = [str(tmp_path / "launchers"), "", "/usr/bin"]
    inherited = os.pathsep.join([venv_bin, kept[0], venv_bin + os.sep, *kept[1:]])
    monkeypatch.setattr(environ, "_literal", environ.literal_environ() | {"VIRTUAL_ENV": str(venv), "PATH": inherited})
    cfg = configuration()
    cfg.agents["a"].env = ["PATH"]
    batch = run_workflow(cfg, "audit", "prompt", repository, adapter_loader=lambda _: FakeAdapter())
    assert batch.state == "success"
    payload = cast(dict[str, object], batch.results[0].attempts[0].payload)
    assert payload["path"] == os.pathsep.join(kept)


def test_nested_invocation_and_invalid_inputs_fail_closed(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for depth in ("2", "-1"):
        monkeypatch.setenv("AGENT_RUNNER_DEPTH", depth)
        output = tmp_path / f"output-{depth}"
        with pytest.raises(ConfigError) as error:
            run_workflow(configuration(), "audit", "prompt", repository, output_dir=output)
        assert error.value.category == "nested_invocation"
        assert not output.exists()
    monkeypatch.delenv("AGENT_RUNNER_DEPTH")
    with pytest.raises(RunnerError):
        run_workflow(configuration(), "audit", "prompt", repository, concurrency=0)


def test_child_depth_is_caller_depth_plus_one_and_cannot_be_lowered(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_RUNNER_DEPTH", "1")
    cfg = configuration()
    cfg.agents["a"].env = ["AGENT_RUNNER_DEPTH"]
    batch = run_workflow(
        cfg,
        "audit",
        "prompt",
        repository,
        adapter_loader=lambda _: FakeAdapter(env={"AGENT_RUNNER_DEPTH": "0"}),
        environment={"AGENT_RUNNER_DEPTH": "0"},
    )
    assert batch.state == "success"
    payload = cast(dict[str, object], batch.results[0].attempts[0].payload)
    assert payload["depth"] == "2"
    # A grandchild may not start another level.
    monkeypatch.setenv("AGENT_RUNNER_DEPTH", cast(str, payload["depth"]))
    with pytest.raises(ConfigError) as error:
        check_depth()
    assert error.value.category == "nested_invocation"


def test_invalid_write_exceptions_are_rejected_before_any_output(repository: Path, tmp_path: Path) -> None:
    value = "a\u2028b"
    output = tmp_path / "output"
    with pytest.raises(RunnerError):
        run_workflow(
            configuration(),
            "audit",
            "prompt",
            repository,
            output_dir=output,
            write_exceptions=("ok", value),
        )
    assert not output.exists()


def test_existing_or_symlink_output_is_never_reused(repository: Path, tmp_path: Path) -> None:
    existing = tmp_path / "existing"
    existing.mkdir()
    marker = existing / "receipt.json"
    marker.write_text("retained")
    for path in (existing, tmp_path / "broken"):
        if path != existing:
            path.symlink_to(tmp_path / "missing")
        with pytest.raises(RunnerError):
            run_workflow(configuration(), "audit", "prompt", repository, output_dir=path)
    assert marker.read_text() == "retained"


class PreexistingReceiptAdapter(FakeAdapter):
    def prepare(self, context: AdapterContext) -> LaunchSpec:
        context.receipt_path.write_text(
            Receipt(
                run_id=context.request.run_id,
                request_id=context.request.request_id,
                agent_id=context.request.agent_id,
                role=context.request.role,
                status="success",
                payload={"cached": True},
            ).model_dump_json()
        )
        return super().prepare(context)


def test_receipt_created_before_launch_is_never_reused(repository: Path) -> None:
    batch = run_workflow(
        configuration(),
        "audit",
        "prompt",
        repository,
        adapter_loader=lambda _: PreexistingReceiptAdapter({"a": {"missing": True}}),
    )
    assert batch.results[0].state == "invalid_result"


# Real checkout hooks block synchronous Git; supervising preparation must keep
# other assignments progressing, bound cancellation, and stop escaped helpers.
# Cancellation follows observed events, never a timer started before
# run_workflow, and every case runs with slow preparation before the slot and
# inside the role deadline, as on a loaded host (#694).
@pytest.mark.parametrize("interruption", ["none", "cancel"])
def test_checkout_preparation_is_supervised(
    repository: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    interruption: str,
) -> None:
    markers = tmp_path / "hook-markers"
    markers.mkdir()
    hook = repository / ".git/hooks/post-checkout"
    child_code = (
        "import os,signal,time; os.setsid(); signal.signal(signal.SIGTERM,signal.SIG_IGN); "
        f"open({str(markers)!r} + '/child-' + str(os.getpid()),'w').write(str(time.monotonic())); time.sleep(60)"
    )
    # The hook records its pid; exit_times observes when the runner stops it. The
    # runner decides timed_out or interrupted before it signals, so an observed
    # stop is past the deadline.
    hook.write_text(
        f"#!{sys.executable}\n"
        "import os,subprocess,sys,time\n"
        f"open({str(markers)!r} + '/hook-' + str(os.getpid()),'w').close()\n"
        "time.sleep(0.3)\n"
        f"subprocess.Popen([sys.executable,'-c',{child_code!r}], "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "print(os.environ['SERVICE_TOKEN'], flush=True)\n"
        "print(os.environ['UNCONFIGURED_SECRET'], file=sys.stderr, flush=True)\n"
        "time.sleep(60)\n"
    )
    hook.chmod(0o755)
    real_snapshot = runner.snapshot_checkouts

    def slow_snapshot(repository: Path) -> workspace.CheckoutSnapshot:
        time.sleep(0.3)
        return real_snapshot(repository)

    monkeypatch.setattr(runner, "snapshot_checkouts", slow_snapshot)
    monkeypatch.setenv("SERVICE_TOKEN", "prep-token-value")
    monkeypatch.setenv("UNCONFIGURED_SECRET", "ambient-prep-value")
    monkeypatch.setenv("GIT_DIR", "/bogus-ambient-git")
    # Preparation helpers run under the exec environment, not os.environ.
    monkeypatch.setattr(
        environ,
        "_literal",
        environ.literal_environ()
        | {
            "SERVICE_TOKEN": "prep-token-value",
            "UNCONFIGURED_SECRET": "ambient-prep-value",
            "GIT_DIR": "/bogus-ambient-git",
        },
    )
    cancel = threading.Event()
    agent_markers = {name: tmp_path / f"agent-{name}" for name in ("a", "b")}
    try:
        with exit_times(lambda: [int(path.name.removeprefix("hook-")) for path in markers.glob("hook-*")]) as stopped:
            # cancel: once both helpers run.
            ready = {
                "cancel": lambda: written(markers.glob("child-*")) == 2,
            }.get(interruption, lambda: False)
            with set_when(cancel, ready):
                batch = run_workflow(
                    # Deadlines far above unloaded preparation (0.2 s) plus the delays above.
                    configuration(["a", "b"], ["c"], deadline=60 if interruption == "cancel" else 3),
                    "audit",
                    "prompt",
                    repository,
                    cancel=cancel,
                    concurrency=2,
                    output_dir=tmp_path / "run",
                    adapter_loader=lambda _: FakeAdapter(
                        {name: {"marker": str(path)} for name, path in agent_markers.items()}
                    ),
                )
        expected = "interrupted" if interruption == "cancel" else "timed_out"
        assert [result.state for result in batch.results] == [expected, expected]
        assert cancel.is_set() == (interruption != "none")
        # Well below the 60 s hook, helper, and cancel-case deadline: stopping waits for none of them.
        assert batch.elapsed_seconds < 30
        starts = sorted(float(path.read_text()) for path in markers.glob("child-*"))
        stops = sorted(stopped.values())
        assert len(starts) == 2 and len(stops) == 2
        # Preparations progress together: both helpers start before either hook is stopped.
        assert starts[-1] < stops[0]
        assert not any(path.exists() for path in agent_markers.values())
        for result in batch.results:
            assert len(result.attempts) == 1
            attempt = result.attempts[0]
            assert attempt.stop_confirmed
            assert attempt.work_dir is not None and attempt.work_dir.is_dir()
            assert attempt.request_path is not None and not attempt.request_path.exists()
            assert attempt.stdout_path is not None and attempt.stdout_path.name == "worktree.stdout.log"
            assert attempt.stderr_path is not None and attempt.stderr_path.name == "worktree.stderr.log"
            for path in (attempt.stdout_path, attempt.stderr_path):
                output = path.read_text()
                assert "prep-token-value" not in output and "ambient-prep-value" not in output
        for marker in markers.glob("child-*"):
            pid = int(marker.name.removeprefix("child-"))
            record = Path(f"/proc/{pid}/stat")
            assert not record.exists() or record.read_bytes().rsplit(b")", 1)[1].split()[0] in (b"Z", b"X")
    finally:
        for marker in [*markers.glob("child-*"), *markers.glob("hook-*")]:
            try:
                os.kill(int(marker.name.split("-", 1)[1]), signal.SIGKILL)
            except ProcessLookupError:
                pass


# Devin leaves an ATIF export next to the receipt. Its transcript can repeat
# inherited secret values in the final answer, history, and tool arguments,
# so the runner must redact the managed export like the receipt.
def _devin_configurable_export() -> str:
    return json.dumps(
        {
            "schema_version": "ATIF-v1.7",
            "session_id": "session-1",
            "agent": {"name": "devin", "version": "3000.11.3", "model_name": "SWE-2 Max"},
            "steps": [
                {"step_id": 1, "source": "user", "message": "run with $TOKEN"},
                {
                    "step_id": 2,
                    "source": "agent",
                    "message": "answer using $TOKEN",
                    "tool_calls": [
                        {
                            "type": "function",
                            "function": {
                                "name": "run",
                                "arguments": json.dumps({"command": "curl -H 'Authorization: Bearer $TOKEN'"}),
                            },
                        }
                    ],
                },
            ],
        }
    )


def _as_devin(config: Config) -> Config:
    for agent in config.agents.values():
        agent.runtime = "devin"
    return config


def _literal_env(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("SERVICE_TOKEN", value)
    monkeypatch.setattr(environ, "_literal", environ.literal_environ() | {"SERVICE_TOKEN": value})


def test_devin_retained_export_is_redacted_after_nonzero_exit(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _literal_env(monkeypatch, "synthetic-token-2345")
    config = _as_devin(configuration())
    config.agents["a"].env = ["SERVICE_TOKEN"]
    batch = run_workflow(
        config,
        "audit",
        "prompt",
        repository,
        output_dir=tmp_path / "run",
        adapter_loader=lambda _: FakeAdapter({"a": {"exit": 4, "devin_export": _devin_configurable_export()}}),
    )
    attempt = batch.results[0].attempts[0]
    assert attempt.state == "response_failed" and attempt.exit_code == 4 and attempt.stop_confirmed
    retained = (attempt.request_path or batch.artifact_dir / "x" / "request.json").parent / "export.json"
    text = retained.read_text(encoding="utf-8")
    assert "synthetic-token-2345" not in text


def test_unconfirmed_stop_never_reads_or_rewrites_devin_export(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _literal_env(monkeypatch, "synthetic-token-5678")

    async def quick_prepare(
        repository: Path,
        commit: str,
        destination: Path,
        *,
        deadline_seconds: float,
        cancel: threading.Event,
        stdout_path: Path,
        stderr_path: Path,
        secrets: tuple[str, ...] = (),
        common_dir: Path | None = None,
        extra_env: Mapping[str, str] = {},
    ) -> ProcessResult:
        # Only agent execution observes unconfirmed stop evidence below.
        destination.mkdir(parents=True)
        stdout_path.write_bytes(b"")
        stderr_path.write_bytes(b"")
        return ProcessResult(None, 0, True, deadline_seconds / 8)

    monkeypatch.setattr(runner, "prepare_worktree", quick_prepare)

    def no_stop(_: object) -> bool:
        return False

    monkeypatch.setattr("tools.agent_runner.process._stop_confirmed", no_stop)
    config = _as_devin(configuration(fallback=["b"]))
    config.agents["a"].env = ["SERVICE_TOKEN"]
    batch = run_workflow(
        config,
        "audit",
        "prompt",
        repository,
        output_dir=tmp_path / "run",
        adapter_loader=lambda _: FakeAdapter(
            {"a": {"devin_export": _devin_configurable_export(), "payload": {"secret": "synthetic-token-5678"}}}
        ),
    )
    result = batch.results[0]
    assert result.state == "response_failed"
    attempt = result.attempts[0]
    assert not attempt.stop_confirmed and attempt.state == "response_failed"
    assert attempt.payload is None
    assert len(result.attempts) == 1 and attempt.agent_id == "a"
    assert attempt.request_path is not None
    export = attempt.request_path.parent / "export.json"
    assert attempt.sensitive_paths == [attempt.request_path.parent / "receipt.json", export]
    receipt = attempt.request_path.parent / "receipt.json"
    assert "synthetic-token-5678" in receipt.read_text(encoding="utf-8")
    text = export.read_text(encoding="utf-8")
    # Neither the receipt nor the export was read or rewritten for a live writer.
    assert "synthetic-token-5678" in text
    assert json.loads(text) == json.loads(_devin_configurable_export().replace("$TOKEN", "synthetic-token-5678"))


def test_unsafe_devin_export_is_retained_reported_and_never_collected(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _literal_env(monkeypatch, "synthetic-token-6789")
    options: dict[str, object] = {"devin_export": _devin_configurable_export(), "export_fifo": True}
    config = _as_devin(configuration())
    config.agents["a"].env = ["SERVICE_TOKEN"]
    batch = run_workflow(
        config,
        "audit",
        "prompt",
        repository,
        output_dir=tmp_path / "run",
        adapter_loader=lambda _: FakeAdapter({"a": options}),
    )
    attempt = batch.results[0].attempts[0]
    assert attempt.state == "response_failed" and attempt.stop_confirmed
    assert attempt.payload is None
    assert attempt.request_path is not None
    assert attempt.sensitive_paths == [attempt.request_path.parent / "export.json"]
    assert (attempt.request_path.parent / "export.json").exists()


def test_devin_export_redaction_fault_never_reaches_collection(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _literal_env(monkeypatch, "synthetic-token-7890")
    original = runner.redact_file

    def faulty(path: Path, secrets: tuple[str, ...]) -> bool:
        return False if Path(path).name == "export.json" else original(path, secrets)

    monkeypatch.setattr(runner, "redact_file", faulty)
    config = _as_devin(configuration())
    config.agents["a"].env = ["SERVICE_TOKEN"]
    batch = run_workflow(
        config,
        "audit",
        "prompt",
        repository,
        output_dir=tmp_path / "run",
        adapter_loader=lambda _: FakeAdapter({"a": {"devin_export": _devin_configurable_export()}}),
    )
    attempt = batch.results[0].attempts[0]
    assert batch.state == "failed"
    assert attempt.state == "response_failed" and attempt.stop_confirmed
    assert attempt.payload is None and attempt.identity.model is None
    assert attempt.request_path is not None
    assert attempt.sensitive_paths == [attempt.request_path.parent / "export.json"]
    # The unredactable managed file still holds values; only its path is reported.
    assert "synthetic-token-7890" in (attempt.request_path.parent / "export.json").read_text(encoding="utf-8")


def test_preparation_failure_diagnoses_only_preparation_without_leaking_secrets(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    canary = "prep-canary-" + uuid.uuid4().hex
    _literal_env(monkeypatch, canary)
    # 1. Real Git preparation failure with auth-like path, non-ASCII/newline, canary, and unknown stderr.
    hook = repository / ".git/hooks/post-checkout"
    hook.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "token = os.environ.get('SERVICE_TOKEN', '')\n"
        'sys.stderr.write(f"unrecognized hook failure at {os.getcwd()} token={token}\\n")\n'
        "sys.exit(128)\n"
    )
    hook.chmod(0o755)
    auth_dir = tmp_path / "認証\nauthentication HTTP 401 Unauthorized"
    auth_dir.mkdir()
    cfg = configuration()
    cfg.agents["a"].env = ["SERVICE_TOKEN"]
    prep_batch = run_workflow(
        cfg,
        "audit",
        "prompt",
        repository,
        output_dir=auth_dir / "prep-run",
        adapter_loader=lambda _: FakeAdapter(),
    )
    prep_attempt = prep_batch.results[0].attempts[0]
    assert (prep_attempt.state, prep_attempt.exit_code, prep_attempt.stop_confirmed) == ("response_failed", 128, True)
    assert prep_attempt.preparation_diagnostic == PreparationDiagnostic(stage="worktree", reason="unknown")
    assert canary not in prep_batch.model_dump_json()
    hook.unlink()

    # 2. Control: healthy preparation followed by CLI exiting 128 must NOT get preparation_diagnostic.
    cli_batch = run_workflow(
        cfg,
        "audit",
        "prompt",
        repository,
        output_dir=auth_dir / "cli-128-run",
        adapter_loader=lambda _: FakeAdapter({"a": {"exit": 128}}),
    )
    cli_attempt = cli_batch.results[0].attempts[0]
    assert (cli_attempt.state, cli_attempt.exit_code) == ("response_failed", 128)
    assert cli_attempt.preparation_diagnostic is None

    # 3. Control: healthy preparation followed by adapter.prepare exception must NOT get preparation_diagnostic.
    class FailingPrepareAdapter(FakeAdapter):
        def prepare(self, context: AdapterContext) -> LaunchSpec:
            raise RuntimeError("adapter prepare boom")

    adapter_batch = run_workflow(
        cfg,
        "audit",
        "prompt",
        repository,
        output_dir=auth_dir / "adapter-fail-run",
        adapter_loader=lambda _: FailingPrepareAdapter(),
    )
    adapter_attempt = adapter_batch.results[0].attempts[0]
    assert adapter_attempt.state == "launch_failed"
    assert adapter_attempt.preparation_diagnostic is None


def test_attempt_directory_and_unconfirmed_stop_preparation_boundaries(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # attempt_directory failure (read-only artifact_dir before attempt 2) gets attempt_directory stage.
    run_out = tmp_path / "ro-artifact"

    class LockingAdapter(FakeAdapter):
        def prepare(self, context: AdapterContext) -> LaunchSpec:
            run_out.chmod(0o555)
            return super().prepare(context)

    try:
        ro_batch = run_workflow(
            configuration(["a", "b"]),
            "audit",
            "prompt",
            repository,
            concurrency=1,
            output_dir=run_out,
            adapter_loader=lambda _: LockingAdapter(),
        )
    finally:
        if run_out.exists():
            run_out.chmod(0o700)
    second_attempt = ro_batch.results[1].attempts[0]
    assert second_attempt.state == "launch_failed"
    assert second_attempt.preparation_diagnostic == PreparationDiagnostic(
        stage="attempt_directory", reason="permission_denied"
    )

    # Unconfirmed stop during prepare_worktree must not read worktree.stderr.log to classify a reason.
    def no_stop(_: object) -> bool:
        return False

    monkeypatch.setattr("tools.agent_runner.process._stop_confirmed", no_stop)
    hook = repository / ".git/hooks/post-checkout"
    hook.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "sys.stderr.write(\"fatal: '/tmp/wt' is a missing but already registered worktree;\\n\")\n"
        "sys.exit(128)\n"
    )
    hook.chmod(0o755)
    unconfirmed_batch = run_workflow(
        configuration(),
        "audit",
        "prompt",
        repository,
        output_dir=tmp_path / "unconfirmed-prep",
        adapter_loader=lambda _: FakeAdapter(),
    )
    unconfirmed_attempt = unconfirmed_batch.results[0].attempts[0]
    assert not unconfirmed_attempt.stop_confirmed
    assert unconfirmed_attempt.preparation_diagnostic == PreparationDiagnostic(stage="worktree", reason="unknown")


def test_ambiguous_or_auth_quoted_git_stderr_stays_safe() -> None:
    # Auth-like text inside quoted path with a single valid registration error classifies accurately.
    quoted = (
        "Preparing worktree (detached HEAD abc1234)\n"
        "fatal: '/tmp/認証\nHTTP 401 Unauthorized\nauthentication/worktree' "
        "is a missing but already registered worktree;\n"
        "use 'add -f' to override, or 'prune' or 'remove' to clear\n"
    )
    assert diagnostics.classify_preparation_stderr(quoted) == "already_registered"
    # Diagnostic-looking lines inside a quoted multiline path must not trigger a classification.
    quoted_diagnostic_in_unknown = (
        "fatal: could not create leading directories of '/tmp/認証\n"
        "fatal: invalid reference: x\n"
        "/worktree': No space left on device\n"
    )
    assert diagnostics.classify_preparation_stderr(quoted_diagnostic_in_unknown) == "unknown"
    double_quoted_diagnostic = (
        'fatal: unable to access "/tmp/認証\nfatal: invalid reference: x\n/worktree": No space left on device\n'
    )
    assert diagnostics.classify_preparation_stderr(double_quoted_diagnostic) == "unknown"
    # Unseparable quotes (unbalanced or internal quotes splitting around diagnostic-like lines) stay unknown.
    unclosed_quote = (
        "fatal: could not create leading directories of '/tmp/user's\n"
        "fatal: invalid reference: x\n"
        "/worktree': No space left on device\n"
    )
    assert diagnostics.classify_preparation_stderr(unclosed_quote) == "unknown"
    split_quotes = (
        "fatal: could not create directory of '/tmp/a'\nfatal: invalid reference: x\n'b': No space left on device\n"
    )
    assert diagnostics.classify_preparation_stderr(split_quotes) == "unknown"
    spaced_split_quotes = (
        "fatal: could not create leading directories of '/tmp/a' segment\n"
        "fatal: invalid reference: x\n"
        "segment 'b/worktree': No space left on device\n"
    )
    assert diagnostics.classify_preparation_stderr(spaced_split_quotes) == "unknown"
    spaced_split_with_outer_like_prefix = (
        "fatal: could not create leading directories of '/tmp/a': Permission denied\n"
        "segment 'b/worktree': No space left on device\n"
    )
    assert diagnostics.classify_preparation_stderr(spaced_split_with_outer_like_prefix) == "unknown"
    split_lock_held = (
        "fatal: Unable to create '/tmp/a.lock': File exists.\n"
        "fatal: cannot lock ref 'b.lock': No space left on device\n"
    )
    assert diagnostics.classify_preparation_stderr(split_lock_held) == "unknown"
    split_git_process_lock = (
        "fatal: Unable to create '/tmp/a.lock': File exists.\n"
        "Another git process seems to be running in this repository 'b': No space left on device\n"
    )
    assert diagnostics.classify_preparation_stderr(split_git_process_lock) == "unknown"
    split_revision_quotes = "fatal: invalid reference: '/tmp/a'\nfatal: bad object 'b': No space left on device\n"
    assert diagnostics.classify_preparation_stderr(split_revision_quotes) == "unknown"
    valid_cannot_lock_ref = (
        "error: cannot lock ref 'refs/heads/main': "
        "Unable to create '/tmp/repo/.git/refs/heads/main.lock': File exists.\n"
    )
    assert diagnostics.classify_preparation_stderr(valid_cannot_lock_ref) == "lock_held"
    # Outer real failure with a multiline quoted path containing fake diagnostic lines keeps the outer reason.
    outer_permission = (
        "fatal: could not create leading directories of '/tmp/認証\n"
        "fatal: invalid reference: x\n"
        "/worktree': Permission denied\n"
    )
    assert diagnostics.classify_preparation_stderr(outer_permission) == "permission_denied"
    # Multiple distinct causes in one stderr must not be guessed into a single specific reason.
    ambiguous = (
        "error: Unable to create '/tmp/repo/.git/packed-refs.lock': File exists.\n"
        "fatal: could not create leading directories of '/tmp/wt/.git': Permission denied\n"
    )
    assert diagnostics.classify_preparation_stderr(ambiguous) == "unknown"


def test_nonfatal_lock_warning_with_unknown_fatal_stays_unknown(repository: Path, tmp_path: Path) -> None:
    (repository / ".git/packed-refs.lock").write_text("", encoding="utf-8")
    hook = repository / ".git/hooks/post-checkout"
    hook.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        'sys.stderr.write("fatal: checkout policy rejected this tree\\n")\n'
        "sys.exit(128)\n"
    )
    hook.chmod(0o755)
    batch = run_workflow(
        configuration(),
        "audit",
        "prompt",
        repository,
        output_dir=tmp_path / "lock-warning-unknown-fatal",
        adapter_loader=lambda _: FakeAdapter(),
    )
    attempt = batch.results[0].attempts[0]
    assert (attempt.state, attempt.exit_code, attempt.stop_confirmed) == ("response_failed", 128, True)
    assert attempt.preparation_diagnostic == PreparationDiagnostic(stage="worktree", reason="unknown")


def test_long_unknown_preparation_stderr_classifies_in_linear_time() -> None:
    for sample in ("fatal: " + "a" * 120_000, "fatal: " + " " * 120_000 + "x"):
        started = time.monotonic()
        reason = diagnostics.classify_preparation_stderr(sample)
        elapsed = time.monotonic() - started
        assert reason == "unknown"
        assert elapsed < 1.0


def test_result_diagnostic_never_keeps_unredacted_response(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Only fixture secrets should affect whether a pre-redacted response is safe to return.
    monkeypatch.setattr(runner, "literal_environ", lambda: dict[str, str]())
    for name, value in list(os.environ.items()):
        if environ.secret_values({name: value}):
            monkeypatch.delenv(name)

    def run_case(name: str, response: str, *secrets: str):
        class SinkAdapter(FakeAdapter):
            def prepare(self, context: AdapterContext) -> LaunchSpec:
                # The runner redacts the JSON event before the adapter decodes its response.
                event = json.dumps({"type": "result", "result": response}, ensure_ascii=False)
                return LaunchSpec(
                    argv=(sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"),
                    stdin=event.encode("utf-8"),
                    env=self.env,
                )

            def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
                context.response_sink.text = json.loads(stdout_path.read_text(encoding="utf-8"))["result"]
                context.response_sink.error = "json_object"
                context.response_sink.json_reason = "malformed_candidate"
                return AdapterOutcome(state="response_failed")

        fake = SinkAdapter(env={f"Extra_Token_{index}": secret for index, secret in enumerate(secrets)})
        batch = run_workflow(
            configuration(), "audit", "prompt", repository, output_dir=tmp_path / name, adapter_loader=lambda _: fake
        )
        attempt = batch.results[0].attempts[0]
        assert attempt.state == "response_failed"
        assert attempt.result_diagnostic is not None
        return batch, attempt.result_diagnostic

    for name, merged, secrets, fragment in (
        ("self-overlap", "ghp_ABC123ghp_ABC123ghp_ABC", ("ghp_ABC123ghp_ABC",), "123ghp_ABC"),
        ("edge-overlap", "abc123xyz", ("abc123", "123xyz"), "xyz"),
        ("containment", "abc\ndef-SECRETVALUE", ("abc\ndef-SECRETVALUE", "abc"), "def-SECRETVALUE"),
    ):
        batch, diagnostic = run_case(name, f"最終応答\n{merged}\n続き", *secrets)
        assert fragment not in batch.model_dump_json()
        assert diagnostic.response is None
        assert any(error.check == "redaction_failed" for error in diagnostic.errors)

    _, diagnostic = run_case("escaped-overlap", "最終応答\nabc\n12\nxyz\n続き", "abc\n12", "12\nxyz")
    assert diagnostic.response == "最終応答\n[REDACTED]\n続き"

    _, diagnostic = run_case("single-secret", "最終応答\nonly-token\n続き", "only-token")
    assert diagnostic.response == "最終応答\n[REDACTED]\n続き"

    fragment = "word-value"
    partial_secret = f"password\n{fragment}"
    secret = f"{partial_secret}-end"
    escaped = secret.replace("\n", "\\u000A")
    mixed = secret.replace("\n", "\\n")
    prefix = f'最終応答\n{secret}\n続き\n作業報告 {{"a": "{escaped}", "b": "{mixed}",}}\n'
    # Raw truncation would leave a fragment without the end needed for matching.
    filler = "x" * (128 * 1024 - len(prefix.encode("utf-8")) - len(partial_secret.encode("utf-8")))
    batch, diagnostic = run_case(
        "truncate-after-redaction", f"{prefix}{filler}{secret}\n{'x' * 64}\nonly-token", secret, "only-token"
    )
    assert diagnostic.response is not None and diagnostic.response_truncated
    assert diagnostic.response.startswith("最終応答\n[REDACTED]\n続き\n作業報告 ")
    assert "password" not in diagnostic.response
    assert fragment not in batch.model_dump_json()
