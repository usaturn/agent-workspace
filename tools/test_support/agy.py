"""実測した agy の stream-json を、一時 HOME の実プロセスで再現する CLI。"""

import json
from pathlib import Path

_SCRIPT = r"""
import argparse
import json
import os
from pathlib import Path
import sys
import time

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
conversation = data.get("conversation_id", "conversation-fake")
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
    sys.stdout.flush()
    if scenario == "malformed" and index == 0:
        print('{"event":')
    if index == 0 and "hold" in data:
        # init を出したあと、release が置かれるまで待つ。並行する attempt の観測を検査するための同期。
        # 待機中も step の ACTIVE 更新を出し続ける（runner の redactor は次の出力が来るまで末尾を保持するため、
        # 無音のままだと init 行が stdout.log に現れない。実際の CLI もイベントを出し続ける）
        # ready は一時ファイルに書き終えてから os.replace で置く（有無だけ待つテストが書きかけを読まないため）
        hold = data["hold"]
        heartbeat = json.dumps(step(0, "ACTIVE", "user_input"), ensure_ascii=False)
        print(heartbeat)
        sys.stdout.flush()
        ready = Path(hold["ready"])
        ready_tmp = ready.with_name(f"{ready.name}.{os.getpid()}.tmp")
        ready_tmp.write_text(str(Path.cwd().parent), encoding="utf-8")
        os.replace(ready_tmp, ready)
        deadline = time.monotonic() + hold.get("timeout_seconds", 30)
        while not Path(hold["release"]).exists():
            if time.monotonic() > deadline:
                print("hold release timed out", file=sys.stderr)
                sys.exit(1)
            time.sleep(0.05)
            print(heartbeat)
            sys.stdout.flush()
        if "response_file" in data and events[-1]["event"] == "result":
            events[-1]["result"]["response"] = Path(data["response_file"]).read_text(encoding="utf-8")
sys.exit(1 if scenario == "authentication" else 0)
"""


def write_agy_cli(directory: Path, *, scenario: str = "success") -> Path:
    """CLI の Python ファイルを返す。隣の scenario.json に実行時の値を追加できる。

    ``scenario`` は success / authentication / incomplete / malformed /
    response_before_input / mixed_conversation / changed_step_type /
    tool_error_without_response / receipt。
    ``observed_model``、``conversation_id``、``result_shape``、``skill_paths`` はテストで設定する。
    ``hold`` は ``{"ready": パス, "release": パス}`` で、init の出力後に同じディレクトリの一時ファイルへ
    attempt ディレクトリを書き終えてから ready に置き換える（ready があれば中身は書き終わっている）。
    release が置かれるまで後続のイベントを出さない（並行 attempt の同期用）。待機中も step 0 の ACTIVE 更新を
    出し続ける（runner の redactor は次の出力まで末尾を保持するため、無音だと init が stdout.log に現れない）。
    ``response_file`` は hold の解放後に最終 result の response として読む JSON ファイル。stdin の user.content を
    最終 response に返し、skill_paths のうち指示に含まれるパスだけを実際に読む。receipt は runner の request.json から
    同じ ID を使って偽装する。
    既定の success は、完了した tool に加え、ACTIVE から ERROR へ終わる tool、初出が
    ERROR の tool、その後の DONE agent_response を含む。
    """
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "agy_cli.py"
    path.write_text(_SCRIPT, encoding="utf-8")
    (directory / "scenario.json").write_text(json.dumps({"scenario": scenario}), encoding="utf-8")
    return path
