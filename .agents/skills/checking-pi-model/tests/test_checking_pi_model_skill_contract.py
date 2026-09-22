from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
SKILL_DIR = REPO_ROOT / ".agents/skills/checking-pi-model"
SKILL_MD = SKILL_DIR / "SKILL.md"
SCRIPT = SKILL_DIR / "scripts/current_pi_model.py"

BLOCK_MARKER = "# checking-pi-model: report the model of the session that is asking"
DESCRIPTION_START = "Use when a pi session must state which AI model and provider it is running"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def frontmatter(content: str) -> str:
    match = re.match(r"---\n(.*?)\n---\n", content, re.DOTALL)
    assert match is not None, "skill frontmatter not found"
    return match.group(1)


def extract_block(content: str) -> str:
    """Extract the documented bash block, tolerating list indentation."""
    pattern = re.compile(r"```bash\n([ \t]*" + re.escape(BLOCK_MARKER) + r"\n.*?)\n[ \t]*```", re.DOTALL)
    match = pattern.search(content)
    assert match is not None, "documented bash block not found in SKILL.md"
    lines = match.group(1).splitlines()
    indents = [len(line) - len(line.lstrip(" ")) for line in lines if line.strip()]
    common = min(indents) if indents else 0
    return "\n".join(line[common:] for line in lines) + "\n"


def write_session(path: Path, cwd: str) -> Path:
    records: list[dict[str, object]] = [
        {
            "type": "session",
            "version": 3,
            "id": "contract-session",
            "timestamp": "2026-09-22T12:00:00.000Z",
            "cwd": cwd,
        },
        {
            "type": "model_change",
            "id": "m1",
            "timestamp": "2026-09-22T12:00:01.000Z",
            "provider": "commandcode",
            "modelId": "deepseek/deepseek-v4.1-flash",
        },
    ]
    path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    return path


def test_skill_directory_name_matches_frontmatter() -> None:
    assert f"name: {SKILL_DIR.name}\n" in read(SKILL_MD)


def test_description_is_a_trigger_and_fits_the_spec_limit() -> None:
    content = frontmatter(read(SKILL_MD))
    assert DESCRIPTION_START in content
    assert len(content) <= 1024


def test_skill_states_the_own_session_rule() -> None:
    content = read(SKILL_MD)
    assert "このセッション自身の記録だけ" in content
    assert "他セッションの `model_change` を根拠にする" in content
    assert "`ps` の pi 起動引数" in content


def test_manual_reads_use_the_same_evidence_rule() -> None:
    content = read(SKILL_MD)
    assert "スクリプトが使えないとき" in content
    assert "`parentSession`" in content
    assert "親セッションや兄弟セッションの JSONL を読むのは根拠にならない" in content


def test_skill_documents_the_script_and_the_exit_codes() -> None:
    content = read(SKILL_MD)
    assert "checking-pi-model/scripts/current_pi_model.py" in content
    assert "0=確定、2=未確定または矛盾、1=使い方の誤り" in content
    assert SCRIPT.is_file()


def test_skill_scope_is_the_pi_runtime_only() -> None:
    content = read(SKILL_MD)
    assert "pi ランタイム専用" in content
    assert "pr-review の `MODEL_NAME` 規約はそのまま" in content


def test_documented_command_runs_and_reports_the_session_model(tmp_path: Path) -> None:
    session = write_session(tmp_path / "session.jsonl", cwd=str(tmp_path.resolve()))
    block = extract_block(read(SKILL_MD))
    result = subprocess.run(
        ["bash", "-c", block, "bash", "--session-file", str(session)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ.get("PATH", "")},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "model: commandcode/deepseek/deepseek-v4.1-flash" in result.stdout
    assert f"session: {session}" in result.stdout
