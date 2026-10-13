"""実 HOME を使わず、移行が設定・記録を失う変更を検出する。"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import cast

import pytest
from pydantic import JsonValue

OLD = "/workspaces/maatlog"
NEW = "/workspaces/agent-workspace"
CHILD = OLD + "/.claude/worktrees/notes"
ROOT = Path(__file__).resolve().parents[3]
MODULE = "tools.devenv_migration.workspace_state"


def put(home: Path, relative: str, data: str | bytes) -> Path:
    path = home / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path


def json_at(path: Path) -> dict[str, JsonValue]:
    return cast(dict[str, JsonValue], json.loads(path.read_bytes()))


def files(home: Path) -> dict[str, bytes | str | None]:
    result: dict[str, bytes | str | None] = {}
    for path in sorted(home.rglob("*")):
        key = path.relative_to(home).as_posix()
        if path.is_symlink():
            result[key] = "symlink:" + os.readlink(path)
        elif path.is_file():
            result[key] = path.read_bytes()
        else:
            result[key] = None
    return result


def run(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, HOME=str(home))
    for key in ("PI_CODING_AGENT_DIR", "PI_CODING_AGENT_SESSION_DIR", "CODEX_HOME", "CLAUDE_CONFIG_DIR"):
        env.pop(key, None)
    return subprocess.run(
        [sys.executable, "-m", MODULE, *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=5
    )


@pytest.fixture
def home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    config: dict[str, JsonValue] = {
        "otherSetting": "そのまま\n" + OLD,
        "projects": {
            OLD: {"hasTrustDialogAccepted": True, "allowedTools": []},
            CHILD: {"hasTrustDialogAccepted": False},
            OLD + "/projects/和文": {"hasTrustDialogAccepted": True},
            OLD + "-sibling": {"hasTrustDialogAccepted": False},
        },
    }
    put(home, ".claude.json", json.dumps(config, ensure_ascii=False)).chmod(0o640)
    put(home, ".claude/projects/-workspaces-maatlog/memory/記憶.md", "一行目\n二行目 " + OLD)
    (home / ".claude/projects/-workspaces-maatlog/empty").mkdir()
    put(home, ".claude/projects/-workspaces-maatlog--claude-worktrees-notes/session.jsonl", '{"cwd":"old"}\n')
    put(home, ".claude/projects/-workspaces-maatlog-sibling/memory.md", "sibling")
    put(
        home,
        ".codex/config.toml",
        '# keep comment\nmodel = "unchanged"\n'
        f'[projects."{OLD}"]\ntrust_level = "trusted"\n'
        f'[projects."{CHILD}"]\ntrust_level = "untrusted"\n'
        f'[projects."{OLD}-sibling"]\ntrust_level = "trusted"\n',
    )
    put(home, ".pi/agent/trust.json", json.dumps({OLD: True, CHILD: False, OLD + "/null": None, "/workspaces": False}))
    put(
        home,
        ".pi/agent/sessions/--workspaces-maatlog--/session.jsonl",
        json.dumps({"type": "session", "version": 3, "id": "fixture", "cwd": OLD})
        + '\n{"type":"message","content":"和文\\n'
        + OLD
        + ' remains"}\n',
    )
    return home


def test_plan_does_not_write_or_print_contents(home: Path) -> None:
    # Catches accidentally applying in plan mode or exposing config / conversation.
    before = files(home)
    result = run(home, "plan")
    assert result.returncode == 0, result.stderr
    assert files(home) == before
    preview = json_at_text(result.stdout)
    assert preview["changes"]
    assert "hasTrustDialogAccepted" not in result.stdout
    assert "一行目" not in result.stdout


def json_at_text(data: str) -> dict[str, JsonValue]:
    return cast(dict[str, JsonValue], json.loads(data))


def test_apply_adds_state_and_guarded_restore_recovers_exact_bytes(home: Path, tmp_path: Path) -> None:
    # Catches deleted old entries, trust escalation, rewritten conversations and incomplete restore.
    before = files(home)
    backup = tmp_path / "backup"
    result = run(home, "apply", "--backup-dir", str(backup))
    assert result.returncode == 0, result.stderr
    claude = json_at(home / ".claude.json")
    projects = cast(dict[str, JsonValue], claude["projects"])
    assert projects[NEW] == {"hasTrustDialogAccepted": True, "allowedTools": []}
    assert projects[NEW + "/.claude/worktrees/notes"] == {"hasTrustDialogAccepted": False}
    assert NEW + "-sibling" not in projects
    assert claude["otherSetting"] == "そのまま\n" + OLD
    codex = tomllib.loads((home / ".codex/config.toml").read_text())
    assert codex["projects"][NEW] == {"trust_level": "trusted"}
    assert codex["projects"][NEW + "/.claude/worktrees/notes"] == {"trust_level": "untrusted"}
    assert (home / ".codex/config.toml").read_bytes().startswith(cast(bytes, before[".codex/config.toml"]))
    trust = json_at(home / ".pi/agent/trust.json")
    assert trust[NEW] is True
    assert trust[NEW + "/.claude/worktrees/notes"] is False
    assert trust[NEW + "/null"] is None
    assert trust["/workspaces"] is False
    assert (home / ".claude/projects/-workspaces-agent-workspace/memory/記憶.md").read_bytes() == cast(
        bytes, before[".claude/projects/-workspaces-maatlog/memory/記憶.md"]
    )
    assert (home / ".claude/projects/-workspaces-agent-workspace/empty").is_dir()
    session = (home / ".pi/agent/sessions/--workspaces-agent-workspace--/session.jsonl").read_bytes()
    header, _, body = session.partition(b"\n")
    assert json.loads(header)["cwd"] == NEW
    assert body == cast(bytes, before[".pi/agent/sessions/--workspaces-maatlog--/session.jsonl"]).partition(b"\n")[2]
    assert stat.S_IMODE(backup.stat().st_mode) == 0o700
    for path in backup.rglob("*"):
        if path.is_file():
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
    applied = files(home)
    assert run(home, "restore", "--backup-dir", str(backup)).returncode == 0
    assert files(home) == applied
    result = run(home, "restore", "--backup-dir", str(backup), "--apply")
    assert result.returncode == 0, result.stderr
    assert files(home) == before
    assert stat.S_IMODE((home / ".claude.json").stat().st_mode) == 0o640


def test_repeated_apply_is_noop_without_new_backup(home: Path, tmp_path: Path) -> None:
    assert run(home, "apply", "--backup-dir", str(tmp_path / "first")).returncode == 0
    before = files(home)
    second = tmp_path / "second"
    result = run(home, "apply", "--backup-dir", str(second))
    assert result.returncode == 0, result.stderr
    assert files(home) == before
    assert not second.exists()


@pytest.mark.parametrize(
    ("relative", "text"),
    [
        (".claude.json", "[]"),
        (".claude.json", '{"projects":{}, "projects":{}}'),
        (".claude.json", '{"projects":[] }'),
        (".claude.json", "{"),
        (".pi/agent/trust.json", '{"/workspaces/maatlog": "yes"}'),
        (".pi/agent/trust.json", '{"/workspaces/maatlog": 1}'),
        (".codex/config.toml", '[projects."/workspaces/maatlog"]\ntrust_level="yes"\n'),
        (".codex/config.toml", '[projects."/workspaces/maatlog"]\nextra="unknown"\n'),
        (".codex/config.toml", "broken ="),
        (".pi/agent/sessions/--workspaces-maatlog--/session.jsonl", "not-json\n"),
        (
            ".pi/agent/sessions/--workspaces-maatlog--/session.jsonl",
            '{"type":"session", "version":999, "cwd":"/workspaces/maatlog", "id":"future"}\n',
        ),
    ],
)
def test_invalid_input_stops_before_any_write(home: Path, tmp_path: Path, relative: str, text: str) -> None:
    put(home, relative, text)
    before = files(home)
    backup = tmp_path / "backup"
    result = run(home, "apply", "--backup-dir", str(backup))
    assert result.returncode == 2, result.stderr
    assert files(home) == before
    assert not backup.exists()


@pytest.mark.parametrize("conflict", ["key", "directory", "symlink", "internal-symlink", "fifo", "lock", "pi-lock"])
def test_conflicts_and_unsafe_paths_are_untouched(home: Path, tmp_path: Path, conflict: str) -> None:
    if conflict == "key":
        trust = json_at(home / ".pi/agent/trust.json")
        trust[NEW] = False
        put(home, ".pi/agent/trust.json", json.dumps(trust))
    elif conflict == "directory":
        put(home, ".claude/projects/-workspaces-agent-workspace/existing", "do not delete")
    elif conflict == "symlink":
        path = home / ".claude.json"
        outside = tmp_path / "outside"
        outside.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(outside)
    elif conflict == "internal-symlink":
        (home / ".claude/projects/-workspaces-maatlog/link").symlink_to(tmp_path)
    elif conflict == "fifo":
        os.mkfifo(home / ".claude/projects/-workspaces-maatlog/pipe")
    elif conflict == "lock":
        put(home, ".agent-workspace-state.lock", "occupied")
    else:
        (home / ".pi/agent/trust.json.lock").mkdir()
    before = files(home)
    backup = tmp_path / "backup"
    result = run(home, "apply", "--backup-dir", str(backup))
    assert result.returncode == 2, result.stderr
    assert files(home) == before
    assert not backup.exists()


@pytest.mark.parametrize("new", [OLD, OLD + "/nested", "/workspaces", "relative", "/workspaces/../elsewhere"])
def test_invalid_root_pair_cannot_expand_trust(home: Path, tmp_path: Path, new: str) -> None:
    before = files(home)
    result = run(home, "apply", "--new-root", new, "--backup-dir", str(tmp_path / "backup"))
    assert result.returncode == 2, result.stderr
    assert files(home) == before


def test_restore_refuses_new_user_changes_without_partial_restore(home: Path, tmp_path: Path) -> None:
    backup = tmp_path / "backup"
    assert run(home, "apply", "--backup-dir", str(backup)).returncode == 0
    put(home, ".claude/projects/-workspaces-agent-workspace/memory/new.md", "new user memory")
    before = files(home)
    result = run(home, "restore", "--backup-dir", str(backup), "--apply")
    assert result.returncode == 2, result.stderr
    assert files(home) == before


def test_existing_backup_is_not_overwritten(home: Path, tmp_path: Path) -> None:
    backup = tmp_path / "backup"
    backup.mkdir()
    put(backup, "existing", "preserve")
    before = files(home)
    result = run(home, "apply", "--backup-dir", str(backup))
    assert result.returncode == 2, result.stderr
    assert files(home) == before
    assert files(backup) == {"existing": b"preserve"}


def test_unmapped_claude_record_needs_explicit_path(home: Path, tmp_path: Path) -> None:
    put(home, ".claude/projects/-workspaces-maatlog-orphan/memory.md", "orphan memory")
    result = run(home, "plan")
    assert result.returncode == 0, result.stdout
    assert json_at_text(result.stdout)["notices"]
    result = run(home, "apply", "--project-path", OLD + "/orphan", "--backup-dir", str(tmp_path / "backup"))
    assert result.returncode == 0, result.stdout
    assert (home / ".claude/projects/-workspaces-agent-workspace-orphan/memory.md").read_text() == "orphan memory"
    assert not (home / ".claude/projects/-workspaces-agent-workspace-sibling").exists()


def test_colliding_claude_root_encoding_is_rejected(home: Path, tmp_path: Path) -> None:
    before = files(home)
    result = run(home, "apply", "--new-root", "/workspaces/maatlog_", "--backup-dir", str(tmp_path / "backup"))
    # Old and new path names are deliberately distinct here, not an encoding collision.
    assert result.returncode == 0, result.stdout
    result = run(home, "restore", "--backup-dir", str(tmp_path / "backup"), "--apply")
    assert result.returncode == 0, result.stdout
    assert files(home) == before
    # '/workspaces/maatlog' and '/workspaces_maatlog' both encode as '-workspaces-maatlog'.
    result = run(home, "apply", "--new-root", "/workspaces_maatlog", "--backup-dir", str(tmp_path / "collision"))
    assert result.returncode == 2, result.stdout
    assert files(home) == before
    assert not (tmp_path / "collision").exists()


def test_inline_toml_table_is_refused_before_write(home: Path, tmp_path: Path) -> None:
    put(home, ".codex/config.toml", 'projects = {"/workspaces/maatlog" = {trust_level = "trusted"}}\n')
    before = files(home)
    result = run(home, "apply", "--backup-dir", str(tmp_path / "backup"))
    assert result.returncode == 2, result.stdout
    assert files(home) == before
    assert not (tmp_path / "backup").exists()


def test_pi_sibling_sessions_are_not_migrated(home: Path, tmp_path: Path) -> None:
    put(
        home,
        ".pi/agent/sessions/--workspaces-maatlog-sibling--/session.jsonl",
        json.dumps({"type": "session", "version": 3, "id": "sibling", "cwd": OLD + "-sibling"}) + "\n",
    )
    result = run(home, "apply", "--backup-dir", str(tmp_path / "backup"))
    assert result.returncode == 0, result.stdout
    assert not (home / ".pi/agent/sessions/--workspaces-agent-workspace-sibling--").exists()


@pytest.mark.parametrize("corruption", ["target", "backup", "manifest-fifo", "delete-original"])
def test_restore_checks_manifest_and_backup_without_writing(home: Path, tmp_path: Path, corruption: str) -> None:
    backup = tmp_path / "backup"
    assert run(home, "apply", "--backup-dir", str(backup)).returncode == 0
    if corruption == "target":
        manifest = json_at(backup / "manifest.json")
        records = cast(list[dict[str, JsonValue]], manifest["records"])
        records[0]["target"] = "../outside"
        put(backup, "manifest.json", json.dumps(manifest))
    elif corruption == "backup":
        put(backup, "0", "corrupted")
    elif corruption == "delete-original":
        manifest = json_at(backup / "manifest.json")
        records = cast(list[dict[str, JsonValue]], manifest["records"])
        records[0]["before_hash"] = None
        put(backup, "manifest.json", json.dumps(manifest))
    else:
        (backup / "manifest.json").unlink()
        os.mkfifo(backup / "manifest.json")
    before = files(home)
    result = run(home, "restore", "--backup-dir", str(backup), "--apply")
    assert result.returncode == 2, result.stdout
    assert files(home) == before


def test_input_drift_is_refused_before_backup(home: Path, tmp_path: Path) -> None:
    from tools.devenv_migration.state_plan import MigrationError, build_plan
    from tools.devenv_migration.workspace_state import apply_plan

    plan = build_plan(home, OLD, NEW, [])
    put(home, ".claude.json", '{"new":"user settings"}')
    before = files(home)
    with pytest.raises(MigrationError):
        apply_plan(home, plan, tmp_path / "backup")
    assert files(home) == before
    assert not (tmp_path / "backup").exists()


def test_partial_apply_retains_backup_and_can_be_restored(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.devenv_migration import workspace_state
    from tools.devenv_migration.state_plan import Snapshot, build_plan

    before = files(home)
    plan = build_plan(home, OLD, NEW, [])
    backup = tmp_path / "backup"
    # Inject a disk failure, not a replacement migration implementation.
    install = workspace_state._install  # pyright: ignore[reportPrivateUsage]

    def disk_failure(path: Path, data: Snapshot, mode: int = 0o600) -> None:
        if path == home / ".codex/config.toml":
            raise OSError("injected disk error")
        install(path, data, mode)

    with monkeypatch.context() as patch:
        patch.setattr(workspace_state, "_install", disk_failure)
        with pytest.raises(OSError):
            workspace_state.apply_plan(home, plan, backup)
    assert files(home) != before
    assert (backup / "manifest.json").is_file()
    assert run(home, "restore", "--backup-dir", str(backup), "--apply").returncode == 0
    assert files(home) == before
