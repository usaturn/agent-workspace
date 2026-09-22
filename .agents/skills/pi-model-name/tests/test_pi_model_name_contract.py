from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
SKILL = REPO_ROOT / ".agents/skills/pi-model-name/SKILL.md"
SCRIPT = REPO_ROOT / ".agents/skills/pi-model-name/scripts/print-pi-model.sh"


def read_skill() -> str:
    return SKILL.read_text(encoding="utf-8")


def test_frontmatter() -> None:
    text = read_skill()
    assert text.startswith("---\n")
    front = text.split("---\n", 2)[1]
    assert "name: pi-model-name" in front
    assert "description:" in front
    assert len(front.encode("utf-8")) < 1024
    desc_line = next(line for line in front.splitlines() if "description:" in line)
    assert "Use when" in desc_line


def test_skill_mentions_runtime_contract() -> None:
    text = read_skill()
    for keyword in ("PI_PROVIDER", "PI_MODEL", "PI_DISTILL_MODEL", "model_change", "MODEL_NAME"):
        assert keyword in text


def test_script_executable() -> None:
    assert SCRIPT.is_file()
    mode = SCRIPT.stat().st_mode
    assert bool(mode & stat.S_IXUSR)


def run_script(args: list[str], env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    for key in ("PI_PROVIDER", "PI_MODEL", "PI_SESSION_ID", "PI_SESSION_FILE", "PI_REASONING_LEVEL"):
        env.pop(key, None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def test_prints_runtime_model() -> None:
    proc = run_script([], {"PI_PROVIDER": "opencode-go", "PI_MODEL": "muse-spark-1.3-contributor"})
    assert proc.returncode == 0
    assert proc.stdout.strip() == "opencode-go/muse-spark-1.3-contributor"


def test_model_only_flag() -> None:
    proc = run_script(["--model"], {"PI_PROVIDER": "opencode-go", "PI_MODEL": "muse-spark-1.3-contributor"})
    assert proc.returncode == 0
    assert proc.stdout.strip() == "muse-spark-1.3-contributor"


def test_json_provenance_runtime() -> None:
    proc = run_script(["--json"], {"PI_PROVIDER": "opencode-go", "PI_MODEL": "muse-spark-1.3-contributor"})
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["provenance"] == "runtime"
    assert payload["model"] == "muse-spark-1.3-contributor"


def test_strict_fails_closed_without_runtime() -> None:
    proc = run_script([])
    assert proc.returncode == 2
    assert "PI_PROVIDER/PI_MODEL" in proc.stderr
    assert "session" in proc.stderr.lower() or "history" in proc.stderr.lower()


def test_history_allowed_only_with_flag(tmp_path: Path) -> None:
    session = tmp_path / "sess.jsonl"
    session.write_text(
        '{"type": "model_change", "id": "a", "provider": "opencode-go", "modelId": "muse-spark-1.3-contributor"}\n',
        encoding="utf-8",
    )
    strict = run_script([], {"PI_SESSION_FILE": str(session)})
    assert strict.returncode == 2
    allowed = run_script(
        ["--allow-session-history", "--model"],
        {"PI_SESSION_FILE": str(session)},
    )
    assert allowed.returncode == 0
    assert allowed.stdout.strip() == "muse-spark-1.3-contributor"
    assert "session-history" in allowed.stderr
