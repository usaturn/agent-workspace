"""Count permission decisions in Claude Code session records without exposing request details."""

import json
import sys
from pathlib import Path
from typing import cast


def classify(decision: dict[str, object] | None) -> str:
    if decision is None:
        return "missing"
    if decision.get("circuitBreaker") == "dangerousRemoval":
        return "safety_check"
    if (
        decision.get("decision") == "accept"
        and decision.get("source") == "config"
        and "circuitBreaker" not in decision
    ):
        return "auto"
    return "prompt"


def _blocks(record: dict[str, object]) -> list[dict[str, object]]:
    message = record.get("message")
    if not isinstance(message, dict):
        return []
    content = cast("dict[str, object]", message).get("content")
    if not isinstance(content, list):
        return []
    return [cast("dict[str, object]", block) for block in cast("list[object]", content) if isinstance(block, dict)]


def summarize(main: Path, index: int) -> dict[str, object]:
    subagent_dir = main.with_suffix("") / "subagents"
    try:
        subagents = sorted(path for path in subagent_dir.iterdir() if path.match("*.jsonl"))
    except FileNotFoundError:
        subagents = []
    paths = [main, *subagents]

    uses: dict[str, str | None] = {}
    decisions: dict[str, dict[str, object]] = {}
    metadata: dict[str, set[str]] = {"version": set(), "permissionMode": set(), "entrypoint": set()}
    unreadable_lines = 0
    for path in paths:
        # Split on LF so a malformed line cannot prevent reading its neighbors.
        with path.open("rb") as stream:
            for raw_line in stream:
                try:
                    line = raw_line.decode("utf-8")
                    if not line.strip():
                        continue
                    decoded: object = json.loads(line)
                except ValueError, RecursionError:
                    unreadable_lines += 1
                    continue
                if not isinstance(decoded, dict):
                    unreadable_lines += 1
                    continue
                record = cast("dict[str, object]", decoded)
                for key, values in metadata.items():
                    value = record.get(key)
                    if isinstance(value, str):
                        values.add(value)
                decision = record.get("permissionDecision")
                for block in _blocks(record):
                    kind = block.get("type")
                    if kind == "tool_use" and record.get("type") == "assistant":
                        use_id = block.get("id")
                        name = block.get("name")
                        if isinstance(use_id, str):
                            uses.setdefault(use_id, name if isinstance(name, str) else None)
                    elif kind == "tool_result" and isinstance(decision, dict):
                        use_id = block.get("tool_use_id")
                        if isinstance(use_id, str):
                            decisions.setdefault(use_id, cast("dict[str, object]", decision))

    requests = {"safety_check": 0, "prompt": 0, "auto": 0, "missing": 0}
    bash_missing = 0
    for use_id, name in uses.items():
        if name == "AskUserQuestion":
            continue
        category = classify(decisions.get(use_id))
        requests[category] += 1
        if name == "Bash" and category == "missing":
            bash_missing += 1
    return {
        "index": index,
        "files": len(paths),
        "unreadable_lines": unreadable_lines,
        "cli_versions": sorted(metadata["version"]),
        "permission_modes": sorted(metadata["permissionMode"]),
        "entrypoints": sorted(metadata["entrypoint"]),
        "requests": requests,
        "bash_missing": bash_missing,
    }


def main(argv: list[str] | None = None) -> int:
    # All arguments are paths, including paths that start with a dash.
    paths = sys.argv[1:] if argv is None else argv
    if not paths:
        print("usage: field_records.py <main.jsonl> [<main.jsonl> ...]", file=sys.stderr)
        return 2
    try:
        sessions = [summarize(Path(path), index) for index, path in enumerate(paths, start=1)]
    except OSError as exc:
        print(f"field_records: {exc.strerror or type(exc).__name__}", file=sys.stderr)
        return 2
    print(json.dumps({"schema_version": 1, "sessions": sessions}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
