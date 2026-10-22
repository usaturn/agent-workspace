"""Consumer-visible regressions from the final independent branch review."""

import subprocess
from pathlib import Path

import pytest

from tools.agent_runner import environ
from tools.agent_runner.adapters import AdapterContext, AdapterOutcome, LaunchSpec
from tools.agent_runner.runner import run_workflow
from tools.agent_runner.tests.test_runner import FakeAdapter, configuration

pytest_plugins = ("tools.test_support.plugin",)
# Only fake agents are launched here; drop AGENT_RUNNER_DEPTH inside each test so a runner agent can run them
pytestmark = pytest.mark.usefixtures("outside_runner")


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


def test_one_fallback_cannot_fill_two_parallel_role_slots(repo: Path) -> None:
    adapter = FakeAdapter({"a": {"missing": True}, "b": {"missing": True}})
    batch = run_workflow(
        configuration(["a", "b"], fallback=["c"]),
        "audit",
        "inspect",
        repo,
        concurrency=2,
        adapter_loader=lambda _: adapter,
    )
    assert sum(attempt.agent_id == "c" for item in batch.results for attempt in item.attempts) == 1
    assert batch.state == "partial_success"
    exhausted = next(item for item in batch.results if item.state != "success")
    assert exhausted.fallback_exhausted


def test_retained_receipts_are_scrubbed_even_when_invalid(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "known-credential-value"
    monkeypatch.setenv("SERVICE_TOKEN", secret)
    options: dict[str, object] = {
        "payload": {"credential": secret},
        "raw": '{"credential":"' + secret,
    }
    batch = run_workflow(
        configuration(), "audit", "inspect", repo, adapter_loader=lambda _: FakeAdapter({"a": options})
    )
    attempt = batch.results[0].attempts[0]
    assert attempt.request_path is not None
    raw = (attempt.request_path.parent / "receipt.json").read_bytes()
    assert secret.encode() not in raw
    assert attempt.sensitive_paths == []
    assert secret not in batch.model_dump_json()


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


# A secret-named value that exists only in the exec environment can still be
# allowlisted into a command; it must be scrubbed from retained output even
# though os.environ never held it.
def test_exec_only_secrets_are_scrubbed_from_command_output(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "exec-env-only-credential-4f2a9c"
    monkeypatch.delenv("SERVICE_TOKEN", raising=False)
    monkeypatch.setattr(environ, "_literal", environ.literal_environ() | {"SERVICE_TOKEN": secret})
    cfg = configuration()
    cfg.agents["a"].env = ["SERVICE_TOKEN"]
    batch = run_workflow(cfg, "audit", "inspect", repo, adapter_loader=lambda _: FakeAdapter())
    assert batch.state == "success" and batch.results[0].state == "success"
    attempt = batch.results[0].attempts[0]
    assert attempt.stdout_path is not None
    stdout = attempt.stdout_path.read_text()
    assert secret not in stdout
