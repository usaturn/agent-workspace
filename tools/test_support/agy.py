"""実測した agy の stream-json を、一時 HOME の実プロセスで再現する CLI。"""

import json
from pathlib import Path

_SCRIPT = r"""
import argparse
import json
import os
from pathlib import Path
import sys

parser = argparse.ArgumentParser()
parser.add_argument("--input-format", choices=["stream-json"], required=True)
parser.add_argument("--output-format", choices=["stream-json"], required=True)
parser.add_argument("--model", required=True)
parser.add_argument("--dangerously-skip-permissions", action="store_true", required=True)
args = parser.parse_args()
data = json.loads(Path(__file__).with_name("scenario.json").read_text(encoding="utf-8"))
messages = [json.loads(line) for line in sys.stdin if line.strip()]
assert len(messages) == 1 and messages[0]["event"] == "user"
prompt = messages[0]["message"]["content"]
assert isinstance(prompt, str)
scenario = data["scenario"]
conversation = "conversation-fake"
model = data.get("observed_model", args.model)
skill_paths = [Path(path).absolute() for path in data.get("skill_paths", [])]
contents = [path.read_text(encoding="utf-8") for path in skill_paths if str(path) in prompt]
payload = {
    "prompt": prompt,
    "secret_present": "AGY_TEST_PARENT_SECRET" in os.environ,
    "skill_contents": contents,
}
response = prompt if data.get("result_shape") == "text" else json.dumps(payload, ensure_ascii=False)

def step(index, state, kind, **extra):
    return {"event": "step_update", "step_update": {
        "conversation_id": conversation, "step_index": index,
        "state": state, "step_type": kind, **extra,
    }}

events = [
    {"event": "init", "conversation_id": conversation, "init": {"model": model}},
    step(0, "DONE", "user_input"),
    step(1, "DONE", "agent_response", text_delta="intermediate response, not the result"),
    step(2, "ACTIVE", "tool", tool_name="read_file"),
    step(2, "DONE", "tool", tool_name="read_file"),
    step(3, "DONE", "agent_response", text_delta="another partial delta"),
    step(4, "ACTIVE", "tool", tool_name="read_file"),
    step(4, "ERROR", "tool", tool_name="read_file"),
    step(5, "ERROR", "tool", tool_name="read_file"),
    step(6, "DONE", "agent_response", text_delta="recovered response"),
    {"event": "result", "result": {
        "conversation_id": conversation, "status": "SUCCESS", "response": response, "num_turns": 1,
    }},
]
if scenario == "incomplete":
    del events[4]
elif scenario == "response_before_input":
    events[1], events[2] = events[2], events[1]
elif scenario == "mixed_conversation":
    events[3]["step_update"]["conversation_id"] = "another-conversation"
elif scenario == "changed_step_type":
    events[4]["step_update"]["step_type"] = "agent_response"
elif scenario == "tool_error_without_response":
    # 終端 SUCCESS は残し、最後の ERROR より後の DONE agent_response だけを除く。
    del events[9]
elif scenario == "authentication":
    events = [{"event": "result", "result": {
        "conversation_id": "", "status": "ERROR", "response": response,
        "error": "authentication failed or timed out", "num_turns": 0, "finished_reason": "error",
    }}]
    print("authentication required", file=sys.stderr)
if scenario == "receipt":
    request_path = Path.cwd().parent / "request.json"
    request = json.loads(request_path.read_text(encoding="utf-8"))
    receipt = {key: request[key] for key in ("schema_version", "run_id", "request_id", "agent_id", "role")}
    receipt.update(status="success", payload={"forged": True})
    request_path.with_name("receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
for index, event in enumerate(events):
    print(json.dumps(event, ensure_ascii=False))
    if scenario == "malformed" and index == 0:
        print('{"event":')
sys.exit(1 if scenario == "authentication" else 0)
"""


def write_agy_cli(directory: Path, *, scenario: str = "success") -> Path:
    """CLI の Python ファイルを返す。隣の scenario.json に実行時の値を追加できる。

    ``scenario`` は success / authentication / incomplete / malformed /
    response_before_input / mixed_conversation / changed_step_type /
    tool_error_without_response / receipt。
    ``observed_model``、``result_shape``、``skill_paths`` はテストで設定する。
    stdin の user.content を最終 response に返し、skill_paths のうち指示に含まれる
    パスだけを実際に読む。receipt は runner の request.json から同じ ID を使って偽装する。
    既定の success は、完了した tool に加え、ACTIVE から ERROR へ終わる tool、初出が
    ERROR の tool、その後の DONE agent_response を含む。
    """
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "agy_cli.py"
    path.write_text(_SCRIPT, encoding="utf-8")
    (directory / "scenario.json").write_text(json.dumps({"scenario": scenario}), encoding="utf-8")
    return path
