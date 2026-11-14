"""Issue #984 の agy 診断を、実 CLI を使わない模擬 stream で比較する。

``uv run --project tools/devenv --no-sync python -m tools.agent_runner.evals.issue_984_probe``
で実行する。一時 repository と実 runner・実 collector を通し、ケースごとに終了コード、
state / reported_state、identity、payload の採否、拒否理由、終端観測だけを JSON で出す。
生ログ・入力本文・モデル出力は出さない。実際の agy・認証・ネットワークは使わない。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from tools.agent_runner.adapters import Adapter, AdapterContext, AdapterOutcome, Capabilities, LaunchSpec, load_adapter
from tools.agent_runner.models import Agent, Assignment, Config, Role, Workflow
from tools.agent_runner.runner import run_workflow

MODEL = "probe-model"
CONVERSATION = "conversation-a"
# 有限分類の外にある値が診断へ残らないことを確かめるための合成値（秘密ではない）。
SYNTHETIC_INVALID_REASON = "unvalidated-diagnostic-value"
# json の入れ子が再帰上限を超え、診断用の走査だけが RecursionError になる行。
_DEEPLY_NESTED_LINE = "[" * 100_000 + "]" * 100_000


class _CorruptingAdapter:
    """collect の診断だけを、検証を通らないインスタンスへ差し替える模擬アダプタ。"""

    capabilities = Capabilities()

    def __init__(self, inner: Adapter) -> None:
        self._inner = inner

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        return self._inner.prepare(context)

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        outcome = self._inner.collect(context, stdout_path, stderr_path)
        diagnostic = outcome.collection_diagnostic
        if diagnostic is None:
            return outcome
        return AdapterOutcome(
            outcome.receipt,
            outcome.identity,
            outcome.state,
            outcome.reported_state,
            denied_tools=outcome.denied_tools,
            collection_diagnostic=diagnostic.model_copy(update={"reason": SYNTHETIC_INVALID_REASON}),
        )


def _line(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


DEFAULT_RESPONSE = _line({"answer": True})


def _step(index: int, state: str, kind: str, conversation: str = CONVERSATION) -> dict[str, object]:
    return {
        "event": "step_update",
        "step_update": {
            "conversation_id": conversation,
            "step_index": index,
            "state": state,
            "step_type": kind,
        },
    }


def _result(status: str, *, conversation: str = CONVERSATION, response: str = DEFAULT_RESPONSE) -> dict[str, object]:
    result: dict[str, object] = {
        "conversation_id": conversation,
        "status": status,
        "response": response,
        "num_turns": 1,
    }
    if status == "ERROR":
        result["error"] = "probe declared an error"
        result["finished_reason"] = "error"
    return {"event": "result", "result": result}


def _events(*, model: str = MODEL) -> list[str]:
    return [
        _line({"event": "init", "conversation_id": CONVERSATION, "init": {"model": model}}),
        _line(_step(0, "DONE", "user_input")),
        _line(_step(1, "DONE", "agent_response")),
        _line(_step(2, "ACTIVE", "tool")),
        _line(_step(2, "DONE", "tool")),
    ]


SCENARIOS: dict[str, dict[str, object]] = {
    "success": {
        "description": "正常な最終 JSON",
        "exit_code": 0,
        "lines": [*_events(), _line(_result("SUCCESS"))],
    },
    "malformed_json_line": {
        "description": "stream の行が不正な JSON（構文不正）の後ろに SUCCESS の終端",
        "exit_code": 0,
        "lines": [*_events(), '{"event":', _line(_result("SUCCESS"))],
    },
    "invalid_final_response": {
        "description": "正常な stream で最終 result.response だけが不正な JSON",
        "exit_code": 0,
        "lines": [*_events(), _line(_result("SUCCESS", response="this is not JSON"))],
    },
    "truncated": {
        "description": "途中で切れた stream（終端なし）",
        "exit_code": 1,
        "lines": [*_events(), '{"event":"step_update","step_update":{"conversation_id":"conversation-a"'],
    },
    "terminal_error": {
        "description": "非 SUCCESS の終端",
        "exit_code": 1,
        "lines": [*_events(), _line(_result("ERROR"))],
    },
    "model_mismatch": {
        "description": "要求と異なるモデルの観測",
        "exit_code": 0,
        "lines": [*_events(model="other-model"), _line(_result("SUCCESS"))],
    },
    "conversation_mismatch": {
        "description": "別の会話の step",
        "exit_code": 0,
        "lines": [
            *_events(),
            _line(_step(3, "DONE", "agent_response", "conversation-b")),
            _line(_result("SUCCESS")),
        ],
    },
    "tool_error_then_success": {
        "description": "ツール ERROR の後に応答が復旧して SUCCESS の終端",
        "exit_code": 0,
        "lines": [
            *_events(),
            _line(_step(3, "ERROR", "tool")),
            _line(_step(4, "DONE", "agent_response")),
            _line(_result("SUCCESS")),
        ],
    },
    "tool_error_without_response": {
        "description": "ツール ERROR の後に応答が無いまま SUCCESS の終端",
        "exit_code": 0,
        "lines": [*_events(), _line(_step(3, "ERROR", "tool")), _line(_result("SUCCESS"))],
    },
    "tool_error_then_error": {
        "description": "ツール ERROR と復旧応答の後に非 SUCCESS の終端",
        "exit_code": 1,
        "lines": [
            *_events(),
            _line(_step(3, "ERROR", "tool")),
            _line(_step(4, "DONE", "agent_response")),
            _line(_result("ERROR")),
        ],
    },
    "tool_error_then_absent": {
        "description": "ツール ERROR と復旧応答の後に終端が無い",
        "exit_code": 1,
        "lines": [*_events(), _line(_step(3, "ERROR", "tool")), _line(_step(4, "DONE", "agent_response"))],
    },
    "duplicate_result": {
        "description": "2 件の result",
        "exit_code": 0,
        "lines": [*_events(), _line(_result("SUCCESS")), _line(_result("SUCCESS"))],
    },
    "event_after_result": {
        "description": "result の後のイベント",
        "exit_code": 0,
        "lines": [*_events(), _line(_result("SUCCESS")), _line(_step(3, "DONE", "agent_response"))],
    },
    "other_conversation_result": {
        "description": "別の会話の result",
        "exit_code": 0,
        "lines": [*_events(), _line(_result("SUCCESS", conversation="conversation-b"))],
    },
    "unknown_event": {
        "description": "未知のイベント",
        "exit_code": 0,
        "lines": [*_events(), _line({"event": "mystery"}), _line(_result("SUCCESS"))],
    },
    "rejected_then_deeply_nested_line": {
        "description": "拒否の後に診断走査だけが読めない深い入れ子の行",
        "exit_code": 0,
        "lines": [*_events(), _line({"event": "mystery"}), _line(_result("SUCCESS")), _DEEPLY_NESTED_LINE],
    },
    "unvalidated_diagnostic_instance": {
        "description": "検証を通らない診断インスタンスを返すアダプタ",
        "exit_code": 0,
        "lines": [*_events(), _line(_result("SUCCESS"))],
        "corrupt_diagnostic": True,
    },
}

# scenario の lines をそのまま標準出力へ書き、宣言した終了コードで終わる模擬 CLI。
_STREAM_CLI = """
import json
import sys
from pathlib import Path

scenario = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
for line in scenario["lines"]:
    sys.stdout.write(line + "\\n")
sys.stdout.flush()
sys.exit(scenario.get("exit_code", 0))
"""


def _git(*args: str) -> None:
    subprocess.run(["git", *args], check=True, capture_output=True, text=True)


def _repository(root: Path) -> Path:
    root.mkdir(parents=True)
    _git("init", "-q", "-b", "main", str(root))
    (root / "file.txt").write_text("probe\n", encoding="utf-8")
    _git("-C", str(root), "add", "file.txt")
    _git("-c", "user.name=Probe", "-c", "user.email=probe@example.invalid", "-C", str(root), "commit", "-qm", "probe")
    return root


def _config(command: list[str]) -> Config:
    return Config(
        agents={"probe": Agent(runtime="agy", command=command, model=MODEL, env=["PATH"])},
        roles={"inspect": Role(writes=False, deadline_seconds=30.0, result_shape="json")},
        workflows={"audit": Workflow(assignments={"inspect": Assignment(agents=["probe"])})},
    )


def _run(repository: Path, base: Path, name: str, scenario: dict[str, object], cli: Path) -> dict[str, object]:
    scenario_path = base / "scenarios" / f"{name}.json"
    scenario_path.parent.mkdir(parents=True, exist_ok=True)
    scenario_path.write_text(json.dumps(scenario), encoding="utf-8")
    loader: Callable[[str], Adapter] = (
        (lambda _runtime: _CorruptingAdapter(load_adapter("agy")))
        if scenario.get("corrupt_diagnostic") is True
        else load_adapter
    )
    batch = run_workflow(
        _config([sys.executable, str(cli), str(scenario_path)]),
        "audit",
        "probe",
        repository,
        concurrency=1,
        output_dir=base / f"artifacts-{name}",
        adapter_loader=loader,
    )
    attempt = batch.results[0].attempts[0]
    diagnostic = attempt.collection_diagnostic
    return {
        "scenario": name,
        "description": scenario["description"],
        "exit_code": attempt.exit_code,
        "stop_confirmed": attempt.stop_confirmed,
        "state": attempt.state,
        "reported_state": attempt.reported_state,
        "identity": attempt.identity.model_dump(mode="json"),
        "payload_accepted": attempt.payload is not None,
        "diagnostic": diagnostic.model_dump(mode="json") if diagnostic is not None else None,
        # 合成した不正値が batch（review.json と同じ形）へ残ったかどうか。
        "invalid_value_retained": SYNTHETIC_INVALID_REASON in batch.model_dump_json(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="結果 JSON の保存先（既定は標準出力）")
    args = parser.parse_args(argv)
    # 入れ子防止の変数が残っていると run_workflow が起動前に止まる。模擬 stream だけを使う。
    os.environ.pop("AGENT_RUNNER_DEPTH", None)
    with tempfile.TemporaryDirectory(prefix="issue-984-probe-") as directory:
        base = Path(directory)
        repository = _repository(base / "repository")
        cli = base / "stream_cli.py"
        cli.write_text(_STREAM_CLI, encoding="utf-8")
        results = [_run(repository, base, name, scenario, cli) for name, scenario in SCENARIOS.items()]
    text = json.dumps({"scenarios": results}, ensure_ascii=False, indent=2)
    if args.output is None:
        print(text)
    else:
        args.output.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
