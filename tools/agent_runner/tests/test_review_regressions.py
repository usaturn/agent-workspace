"""Consumer-visible regressions from the final independent branch review."""

import json
import subprocess
import threading
from pathlib import Path
from typing import Any

import pytest

from tools.agent_runner import process
from tools.agent_runner.adapters import AdapterContext, AdapterOutcome, LaunchSpec
from tools.agent_runner.runner import run_workflow
from tools.agent_runner.tests.test_runner import FakeAdapter, configuration


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    for args in (["init", "-q"], ["config", "user.name", "Test"], ["config", "user.email", "test@example.invalid"]):
        subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)
    (root / "file").write_text("original")
    subprocess.run(["git", "-C", str(root), "add", "file"], capture_output=True, check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "fixture"], capture_output=True, check=True)
    return root


@pytest.mark.parametrize("concurrency", [1, 2])
def test_one_fallback_cannot_fill_two_parallel_role_slots(repo: Path, concurrency: int) -> None:
    adapter = FakeAdapter({"a": {"missing": True}, "b": {"missing": True}})
    batch = run_workflow(
        configuration(["a", "b"], fallback=["c"]),
        "audit",
        "inspect",
        repo,
        concurrency=concurrency,
        adapter_loader=lambda _: adapter,
    )
    assert sum(attempt.agent_id == "c" for item in batch.results for attempt in item.attempts) == 1
    assert batch.state == "partial_success"
    exhausted = next(item for item in batch.results if item.state != "success")
    assert exhausted.fallback_exhausted


@pytest.mark.parametrize("malformed", [False, True])
def test_retained_receipts_are_scrubbed_even_when_invalid(
    repo: Path, monkeypatch: pytest.MonkeyPatch, malformed: bool
) -> None:
    secret = "known-credential-value"
    monkeypatch.setenv("SERVICE_TOKEN", secret)
    options: dict[str, object] = {"payload": {"credential": secret}}
    if malformed:
        options["raw"] = '{"credential":"' + secret
    batch = run_workflow(
        configuration(), "audit", "inspect", repo, adapter_loader=lambda _: FakeAdapter({"a": options})
    )
    attempt = batch.results[0].attempts[0]
    assert attempt.request_path is not None
    raw = (attempt.request_path.parent / "receipt.json").read_bytes()
    assert secret.encode() not in raw
    assert b"[REDACTED]" in raw
    assert attempt.sensitive_paths == []
    assert secret not in batch.model_dump_json()
    if not malformed:
        assert json.loads(raw)["payload"]["credential"] == "[REDACTED]"


def test_abnormal_exit_without_receipt_is_response_failure(repo: Path) -> None:
    batch = run_workflow(
        configuration(),
        "audit",
        "inspect",
        repo,
        adapter_loader=lambda _: FakeAdapter({"a": {"missing": True, "exit": 7}}),
    )
    attempt = batch.results[0].attempts[0]
    assert attempt.state == "response_failed"
    assert attempt.exit_code == 7


class FifoAdapter(FakeAdapter):
    collected = False

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        original = super().prepare(context)
        command = "import os; os.mkfifo(" + repr(str(context.receipt_path)) + ")"
        return type(original)((context.agent.command[0], "-c", command), b"")

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        self.collected = True
        raise AssertionError("collector must not run on a nonregular receipt")


def test_nonregular_receipt_is_rejected_before_adapter_reads_it(repo: Path) -> None:
    adapter = FifoAdapter()
    batch = run_workflow(configuration(), "audit", "inspect", repo, adapter_loader=lambda _: adapter)
    assert batch.results[0].state == "invalid_result"
    assert not adapter.collected


class NeverCollect(FakeAdapter):
    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        raise AssertionError("must not collect while process stop is unconfirmed")


def test_unconfirmed_stop_does_not_read_or_rewrite_live_receipt(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original = process.execute
    calls = 0

    async def unconfirmed(*args: Any, **kwargs: Any) -> process.ProcessResult:
        nonlocal calls
        calls += 1
        result = await original(*args, **kwargs)
        return process.ProcessResult(result.state, result.exit_code, False, result.elapsed_seconds)

    # Patch the agent execute only; worktree preparation has its own real execute.
    monkeypatch.setattr("tools.agent_runner.runner.execute", unconfirmed)
    secret = "retained-live-credential"
    monkeypatch.setenv("SERVICE_TOKEN", secret)
    batch = run_workflow(
        configuration(fallback=["b"]),
        "audit",
        "inspect",
        repo,
        cancel=threading.Event(),
        adapter_loader=lambda _: NeverCollect({"a": {"payload": {"credential": secret}}}),
    )
    attempt = batch.results[0].attempts[0]
    assert calls == 1
    assert attempt.state == "response_failed" and not attempt.stop_confirmed
    assert attempt.request_path is not None
    path = attempt.request_path.parent / "receipt.json"
    assert attempt.sensitive_paths == [path]
    assert secret in path.read_text()
    assert secret not in batch.model_dump_json()


class HugeReceipt(FakeAdapter):
    collected = False

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        original = super().prepare(context)
        command = (
            f"from pathlib import Path; Path({str(context.receipt_path)!r}).write_bytes(b'x' * (17 * 1024 * 1024))"
        )
        return type(original)((context.agent.command[0], "-c", command), b"")

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        self.collected = True
        raise AssertionError("must not read unlimited receipt")


def test_oversized_receipt_rejected_before_unbounded_collection(repo: Path) -> None:
    adapter = HugeReceipt()
    batch = run_workflow(configuration(), "audit", "inspect", repo, adapter_loader=lambda _: adapter)
    assert batch.results[0].state == "invalid_result"
    assert not adapter.collected
