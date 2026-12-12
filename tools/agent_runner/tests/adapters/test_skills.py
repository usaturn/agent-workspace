"""Successful-read provenance must not block on a replaced non-regular file."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

# A blocking open never returns, so any finite deadline catches it. Leave room
# for Python startup and the import under full-suite load (#774).
CHILD_TIMEOUT = 60


def test_replaced_skill_fifo_is_unknown_without_blocking(tmp_path: Path) -> None:
    skill = tmp_path / "skills" / "alpha" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("observed skill", encoding="utf-8")
    # A task can successfully read the regular file and then replace it with a FIFO.
    skill.unlink()
    os.mkfifo(skill)
    process = subprocess.run(
        [
            sys.executable,
            "-c",
            "import json, sys; from tools.agent_runner.adapters.skills import verified_versions; "
            "print(json.dumps(verified_versions([(sys.argv[1], 'observed skill')])) )",
            str(skill),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=CHILD_TIMEOUT,
    )
    assert json.loads(process.stdout) == {}


def test_skill_md_paths_match_the_previous_regex() -> None:
    from tools.agent_runner.adapters.skills import skill_md_paths

    previous = re.compile(r"[^\s\"'`]*SKILL\.md")
    text = (
        "/workspaces/x/.agents/skills/foo/SKILL.md\n"
        "cat /path/skills/foo/SKILL.md　.claude/skills/foo/SKILL.md\x1c"
        "/control-separated/SKILL.md "
        "\"/quoted/SKILL.md.bak\"'/single/SKILL.md'`/backtick/SKILL.md` "
        "aSKILL.mdbSKILL.md SKILL.md SKILL .md "
        ".claude/skills/foo/SKILL.md"
    )
    assert skill_md_paths(text) == previous.findall(text)


def test_long_strings_do_not_stall_pi_and_devin_skill_targets() -> None:
    # Generate the payload in the child so it cannot appear in the command or timeout report.
    code = """
import base64
import json

from tools.agent_runner.adapters import devin, pi

body = base64.b64encode(bytes(range(256)) * 2930).decode()[:1_000_000]
head = "SKILL.md" + body
pi._skill_targets([{"a": body, "b": head}], [])
devin._skill_targets({"steps": [{"tool_calls": [{"function": {
    "name": "read", "arguments": json.dumps({"a": body, "b": head}),
}}]}]})
"""
    subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        timeout=CHILD_TIMEOUT,
    )
