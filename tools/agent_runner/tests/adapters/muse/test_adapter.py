"""Exercise selection of the final Muse response from mixed JSONL events."""

import json
from pathlib import Path

from tools.agent_runner.adapters import AdapterContext, load_adapter
from tools.agent_runner.models import Agent, Request, Role


def test_only_the_target_runs_completed_terminal_is_the_answer(tmp_path: Path) -> None:
    adapter = load_adapter("muse")
    work_dir = tmp_path / "worktree"
    work_dir.mkdir()
    attempt = tmp_path / "attempt"
    attempt.mkdir()
    request = Request(
        run_id="run-1",
        request_id="req-1",
        agent_id="agent-a",
        role="inspect",
        work_dir=work_dir,
        prompt="日本語の依頼\n2 行目",
        deadline_seconds=60.0,
        result_shape="text",
    )
    agent = Agent(runtime="muse", command=["muse", "exec"], model="configured-model")
    role = Role(writes=False, deadline_seconds=60.0, result_shape="text")
    stdout = attempt / "stdout.log"
    stderr = attempt / "stderr.log"
    stderr.write_text("", encoding="utf-8")

    def event(
        sequence: int,
        payload_type: str,
        kind: str,
        *,
        run: str = "run-1",
        stream_kind: str = "session",
        ephemeral: bool = False,
        **fields: object,
    ) -> str:
        return json.dumps(
            {
                "schema_version": 1,
                "id": f"event-{stream_kind}-{sequence}",
                "stream": {"kind": stream_kind, "id": "session-1"},
                "sequence": sequence,
                "recorded_at": 1796793173517218 + sequence,
                "record_type": "status" if ephemeral else "event",
                "durability": "ephemeral" if ephemeral else "durable",
                "causation_id": run,
                "payload_type": payload_type,
                "payload_schema_version": 1,
                "payload": {
                    "command_id": run,
                    "kind": kind,
                    "run_stream": {"kind": "run", "id": run},
                    **fields,
                },
            },
            ensure_ascii=False,
        )

    started = event(5, "run.lifecycle.started", "run_started", prompt=request.prompt)
    delta = event(12, "run.output.delta", "run_output_delta", ephemeral=True, text="途中の表示")
    child = event(
        14,
        "task.lifecycle.completed",
        "task_lifecycle",
        event={"kind": "completed", "task_id": "task-1"},
        task_id="task-1",
        task_stream={"kind": "task", "id": "task-1"},
    )
    usage = event(
        1,
        "run.usage",
        "run_usage",
        stream_kind="exec.usage",
        ephemeral=True,
        models=[
            {
                "model": "muse-wonder-1.0",
                "input_tokens": 10,
                "output_tokens": 2,
                "cached_tokens": 0,
                "reasoning_tokens": 1,
                "calls": 1,
            }
        ],
    )
    completed = event(21, "run.terminal.completed", "run_terminal", terminal="completed", text="最終回答")
    stdout.write_text("\n".join((started, delta, child, usage, completed)), encoding="utf-8")
    context = AdapterContext(request, agent, role, work_dir, attempt / "receipt.json")
    outcome = adapter.collect(context, stdout, stderr)
    assert outcome.receipt is not None
    assert outcome.receipt.status == "success"
    assert outcome.receipt.payload == "最終回答"
    assert outcome.identity.model == "muse-wonder-1.0"
    assert outcome.identity.session_id == "session-1"

    other = event(21, "run.terminal.completed", "run_terminal", run="run-2", terminal="completed", text="別の回答")
    stdout.write_text("\n".join((started, delta, other)), encoding="utf-8")
    context = AdapterContext(request, agent, role, work_dir, attempt / "receipt.json")
    outcome = adapter.collect(context, stdout, stderr)
    assert outcome.receipt is None or outcome.receipt.status != "success"
    assert context.response_sink.text not in {"途中の表示", "別の回答"}

    failed = event(22, "run.terminal.failed", "run_terminal", terminal="failed", text="失敗時の本文")
    stdout.write_text("\n".join((started, delta, failed)), encoding="utf-8")
    context = AdapterContext(request, agent, role, work_dir, attempt / "receipt.json")
    outcome = adapter.collect(context, stdout, stderr)
    assert outcome.receipt is None or outcome.receipt.status != "success"
