"""Fake `codex exec`: reads stdin, emits JSONL events, honors --fail-auth/--fail-bad."""

import json
import sys

SESSION = "f0f0f0f0-5660-4000-8000-000000000001"


def main() -> int:
    sys.stdin.read()
    if "--fail-auth" in sys.argv:
        print("Error: not logged in. Run 'codex login' first.", file=sys.stderr)
        return 1
    print(json.dumps({"type": "thread.started", "thread_id": SESSION}))
    if "--fail-bad" in sys.argv:
        print(json.dumps({"type": "error", "message": "turn failed"}))
        return 0
    text = json.dumps({"answer": 42})
    print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": text}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
