"""Headless-shaped fake CLI; validates managed flags, writes private artifacts."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def main() -> int:
    mode = sys.argv[1]
    args = sys.argv[2:]
    assert args[:2] == ["--profile", "headless"]
    assert args[-2:] == ["--json", "-"]
    prompt = sys.stdin.read()
    patch = json.loads(Path(args[args.index("--patch") + 1]).read_text())
    rows = {row["id"]: row for row in patch}
    route = next(iter(rows["llm-pi-ai"]["config"]["providers"].values()))
    key = os.environ.get(route["apiKeyEnv"], "")
    state = Path(os.environ["DSH_HOME"])
    capture = {
        "prompt": prompt,
        "home": os.environ["HOME"],
        "dsh_home": str(state),
        "telemetry": os.environ["DSH_TELEMETRY_MODE"],
        "depth": os.environ["AGENT_RUNNER_DEPTH"],
        "parent_model": os.environ.get("PI_MODEL"),
        "key_present": bool(key),
    }
    (state / "capture.json").write_text(json.dumps(capture, ensure_ascii=False))
    if mode == "symlink":
        (state / "foreign-link").symlink_to(Path.cwd() / "README.md")
    elif mode == "fifo":
        os.mkfifo(state / "session.fifo")
    else:
        (state / "session.jsonl").write_text(json.dumps({"tool": key}) + "\n")
    if mode in {"hang", "descendant"}:
        child = subprocess.Popen(
            [sys.executable, "-c", "import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);time.sleep(600)"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        (Path.cwd() / "child.pid").write_text(str(child.pid))
        if mode == "hang":
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            time.sleep(600)
    reason: dict[str, object] = {"kind": "completed"}
    text = json.dumps({"ok": True, "prompt": prompt, "secret": key})
    if mode == "auth":
        reason = {"kind": "error", "error": {"code": "MISSING_CREDENTIAL", "message": "missing"}}
        text = ""
    events: list[dict[str, object]] = [
        {"type": "session", "sessionId": "fake-observed", "cwd": str(Path.cwd())},
        {"type": "status", "phase": "turn_start", "turn": 1},
    ]
    if mode == "approval":
        events.append({"type": "tool_result", "callId": "call", "status": "error", "result": "APPROVAL_REQUIRED"})
    events.extend(
        [
            {"type": "status", "phase": "turn_end", "turn": 1, "reason": reason},
            {"type": "final", "text": text},
        ]
    )
    for event in events:
        print(json.dumps(event, ensure_ascii=False), flush=True)
    if mode == "malformed":
        print("broken {")
    return 1 if mode in {"auth", "nonzero"} else 0


if __name__ == "__main__":
    sys.exit(main())
