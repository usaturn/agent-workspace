"""Response retention across runner collection and artifact cleanup."""

import json
import shutil
import subprocess
import sys
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from tools.agent_runner import responses
from tools.agent_runner.adapters import AdapterContext, AdapterOutcome
from tools.agent_runner.models import Agent, Assignment, Config, ResultShape, Role, Workflow
from tools.agent_runner.runner import run_workflow
from tools.agent_runner.tests.adapters.pi.test_adapter import (  # Reuse the existing Pi event fixture format.
    _agent_end,  # pyright: ignore[reportPrivateUsage]
    _assistant,  # pyright: ignore[reportPrivateUsage]
    _session,  # pyright: ignore[reportPrivateUsage]
)
from tools.agent_runner.tests.test_runner import _SCRIPT as FAKE_SCRIPT  # pyright: ignore[reportPrivateUsage]
from tools.agent_runner.tests.test_runner import FakeAdapter
from tools.agent_runner.tests.test_runner import repository as repository

pytest_plugins = ("tools.test_support.plugin",)
pytestmark = pytest.mark.usefixtures("outside_runner")


def _configuration(script: str, shape: ResultShape, *, agent_id: str | None = None) -> Config:
    if agent_id is None:
        agent_id = next(name for name, runtime in responses.template_agents().items() if runtime == "pi")
    return Config(
        agents={agent_id: Agent(runtime="pi", command=[sys.executable, "-c", script], model="fixture")},
        roles={"inspect": Role(writes=False, skills=[], deadline_seconds=5.0, result_shape=shape)},
        workflows={"audit": Workflow(assignments={"inspect": Assignment(agents=[agent_id])})},
    )


def test_saved_response_and_references_never_keep_secret_values(repository: Path, tmp_path: Path) -> None:
    secret = "runner-private-fixture-credential"
    reference = "https://github.com/example/demo/pull/7"

    class ResponseAdapter(FakeAdapter):
        def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
            context.response_sink.text = f"Final response: {self.env['SERVICE_TOKEN']}"
            return super().collect(context, stdout_path, stderr_path)

    config = _configuration(FAKE_SCRIPT, "text")
    agent_id = next(iter(config.agents))
    fake = ResponseAdapter({agent_id: {"payload": "Reviewed"}}, env={"SERVICE_TOKEN": secret})
    batch = run_workflow(
        config,
        "audit",
        f"Review https://github.com/{secret}/demo/pull/7/files and {reference}",
        repository,
        output_dir=tmp_path / "run",
        adapter_loader=lambda _: fake,
        references=[reference],
        response_store=tmp_path / "store",
    )
    record = batch.results[0].attempts[0].response_record
    assert record is not None and record.state == "saved" and record.path is not None
    saved = record.path.read_text(encoding="utf-8")
    assert secret not in saved
    entry = json.loads(saved)
    assert "[REDACTED]" in entry["response"]
    assert "https://github.com/[REDACTED]/demo/pull/7" in entry["prompt_references"]
    assert entry["subject_references"] == [reference]


def test_saved_response_is_the_final_text_before_json_extraction(repository: Path, tmp_path: Path) -> None:
    final_text = '日本語の説明\n\n```json\n{"ok": true, "note": "改行\\nを含む"}\n```\n\n後ろの説明'
    events = [_session(), _agent_end([_assistant(final_text)]), {"type": "agent_settled"}]
    ndjson = "\n".join(json.dumps(event) for event in events)
    script = f"print({ndjson!r})"
    reference = "#1155"
    batch = run_workflow(
        _configuration(script, "json"),
        "audit",
        f"対象は{reference}です",
        repository,
        output_dir=tmp_path / "run",
        response_store=tmp_path / "store",
    )
    attempt = batch.results[0].attempts[0]
    assert attempt.response_record is not None and attempt.response_record.path is not None
    assert attempt.work_dir is not None
    subprocess.run(["git", "-C", str(repository), "worktree", "remove", str(attempt.work_dir)], check=True)
    shutil.rmtree(batch.artifact_dir)
    entry = json.loads(attempt.response_record.path.read_text(encoding="utf-8"))
    assert entry["response"] == final_text
    assert entry["prompt_references"] == [reference]
    assert attempt.payload == {"ok": True, "note": "改行\nを含む"}


def test_incomplete_final_response_is_not_saved(repository: Path, tmp_path: Path) -> None:
    progress = "途中経過: これからツールを実行します"
    events = [_session(), _agent_end([_assistant(progress, stop_reason="toolUse")])]
    ndjson = "\n".join(json.dumps(event) for event in events)
    store = tmp_path / "store"
    batch = run_workflow(
        _configuration(f"print({ndjson!r})", "text"),
        "audit",
        "依頼",
        repository,
        output_dir=tmp_path / "run",
        response_store=store,
    )
    attempt = batch.results[0].attempts[0]
    assert attempt.result_diagnostic is not None and attempt.result_diagnostic.response == progress
    record = attempt.response_record
    assert record is not None and (record.state, record.reason) == ("skipped", "no_response")
    assert not list(store.rglob("*.json"))


def _entry(day: date) -> responses.ResponseEntry:
    return responses.ResponseEntry(
        schema_version=1,
        saved_at=datetime.combine(day, time.min, UTC).isoformat().replace("+00:00", "Z"),
        run_id=uuid4().hex,
        request_id=uuid4().hex,
        attempt=1,
        workflow="audit",
        role="inspect",
        agent_id="fixture",
        runtime="pi",
        result_shape="text",
        state="success",
        subject_references=[],
        prompt_references=[],
        response="reviewed",
        response_length=len(b"reviewed"),
    )


def test_batch_without_template_agents_leaves_default_store_alone(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repository / ".gitignore").write_text("/tmp/\n", encoding="utf-8")
    template_path = Path(".devcontainer/agent-runner.toml")
    template = repository / template_path
    template.parent.mkdir()
    shutil.copyfile(Path(__file__).resolve().parents[3] / template_path, template)
    monkeypatch.setattr(responses, "_checkout", lambda: repository)
    old = datetime.now(UTC).date() - timedelta(days=31)
    expired = responses.write_entry(responses.default_store(), _entry(old))
    events = [_session(), _agent_end([_assistant("完了")]), {"type": "agent_settled"}]
    ndjson = "\n".join(json.dumps(event) for event in events)

    batch = run_workflow(
        _configuration(f"print({ndjson!r})", "text", agent_id="unlisted-test-agent"),
        "audit",
        "依頼",
        repository,
        output_dir=tmp_path / "run",
    )
    record = batch.results[0].attempts[0].response_record
    assert record is not None and (record.state, record.reason) == ("skipped", "not_in_template")
    assert expired.is_file()


def test_prune_removes_only_expired_entries_written_by_the_runner(tmp_path: Path) -> None:
    store = tmp_path / "store"
    today = datetime.now(UTC).date()
    old = today - timedelta(days=31)

    old_written = responses.write_entry(store, _entry(old))
    old_forged = old_written.with_name(f"{uuid4().hex}.{uuid4().hex}.attempt-1.json")
    old_forged.write_text(old_written.read_text(encoding="utf-8"), encoding="utf-8")
    old_other = old_written.with_name("notes.json")
    old_other.write_text("{}", encoding="utf-8")
    outside = responses.write_entry(tmp_path / "outside", _entry(old))
    old_link = old_written.with_name(outside.name)
    old_link.symlink_to(outside)
    recent_written = responses.write_entry(store, _entry(today))
    undated_written = responses.write_entry(store, _entry(old))
    undated_dir = store / "undated"
    undated_dir.mkdir()
    undated_written = undated_written.rename(undated_dir / undated_written.name)

    responses.prune(store, today=today)

    assert not old_written.exists()
    assert old_forged.exists() and old_other.exists()
    assert old_link.is_symlink() and outside.exists()
    assert recent_written.exists() and undated_written.exists()
