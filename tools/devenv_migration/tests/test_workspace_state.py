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
# Only a child that never returns (such as one blocked on a FIFO) should hit
# this deadline; the tests check the migration, not its speed. Full-suite load
# has stretched this sub-second child past 5 s (#774).
CHILD_TIMEOUT = 60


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
        [sys.executable, "-m", MODULE, *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=CHILD_TIMEOUT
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
        # A top-level session names its directory; '/workspaces-maatlog' encodes to the same name.
        (
            ".pi/agent/sessions/--workspaces-maatlog--/other.jsonl",
            '{"type":"session", "version":3, "cwd":"/workspaces/maatlog/elsewhere", "id":"other"}\n',
        ),
        (
            ".pi/agent/sessions/--workspaces-maatlog--/other.jsonl",
            '{"type":"session", "version":3, "cwd":"/workspaces-maatlog", "id":"other"}\n',
        ),
        # Nested subagent sessions may use another cwd, but still need a supported header.
        (".pi/agent/sessions/--workspaces-maatlog--/parent/run-0/session.jsonl", "not-json\n"),
        (
            ".pi/agent/sessions/--workspaces-maatlog--/parent/forks/future.jsonl",
            '{"type":"session", "version":999, "cwd":"/tmp/work", "id":"future"}\n',
        ),
        (".pi/agent/sessions/--workspaces-maatlog--/parent/forks/no-cwd.jsonl", '{"type":"session", "id":"x"}\n'),
        (
            ".pi/agent/sessions/--workspaces-maatlog--/parent/forks/relative.jsonl",
            '{"type":"session", "version":3, "cwd":"workspaces/maatlog", "id":"relative"}\n',
        ),
        (
            ".pi/agent/sessions/--workspaces-maatlog--/parent/forks/dotdot.jsonl",
            '{"type":"session", "version":3, "cwd":"/workspaces/maatlog/../elsewhere", "id":"dotdot"}\n',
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


SESSIONS = ".pi/agent/sessions/"
PI_BODY = '{"type":"message","content":"和文\\n' + OLD + ' remains"}\n{"type":"message","content":"二行目"}\n'
# Header cwd before -> after apply. Only paths inside the old root move.
PI_CWD = {
    OLD: NEW,
    CHILD: NEW + "/.claude/worktrees/notes",
    OLD + "/.claude/worktrees/和文 notes": NEW + "/.claude/worktrees/和文 notes",
    "/tmp/pi-subagent.x1/work": "/tmp/pi-subagent.x1/work",
    OLD + "-sibling/repo": OLD + "-sibling/repo",
}


def pi_session(cwd: str, session_id: str, version: int | None) -> str:
    header: dict[str, JsonValue] = {"type": "session", "id": session_id, "cwd": cwd}
    if version is not None:
        header["version"] = version
    return json.dumps(header, ensure_ascii=False) + "\n" + PI_BODY


def add_pi_subagent_sessions(home: Path, parent_version: int | None) -> dict[str, str]:
    """Current Pi stores subagent sessions below the parent session; returns old -> new directory."""
    root = SESSIONS + "--workspaces-maatlog--/"
    put(home, root + "session.jsonl", pi_session(OLD, "parent", parent_version))
    put(home, root + "parent/run-0/session.jsonl", pi_session(OLD + "/.claude/worktrees/和文 notes", "run", 3))
    put(home, root + "parent/run-0/output.md", "子の出力\n" + OLD)
    put(home, root + "parent/forks/same.jsonl", pi_session(OLD, "fork-same", 2))
    put(home, root + "parent/forks/outside.jsonl", pi_session("/tmp/pi-subagent.x1/work", "fork-outside", 3))
    put(home, root + "parent/run-1/a/b/session.jsonl", pi_session(OLD + "-sibling/repo", "deep-sibling", 1))
    worktree = SESSIONS + "--workspaces-maatlog-.claude-worktrees-notes--/"
    put(home, worktree + "session.jsonl", pi_session(CHILD, "worktree", 2))
    put(home, worktree + "worktree/run-0/session.jsonl", pi_session("/tmp/pi-subagent.x1/work", "child", None))
    return {
        root: SESSIONS + "--workspaces-agent-workspace--/",
        worktree: SESSIONS + "--workspaces-agent-workspace-.claude-worktrees-notes--/",
    }


@pytest.mark.parametrize("parent_version", [None, 2, 3])
def test_pi_subagent_sessions_keep_their_own_cwd(home: Path, tmp_path: Path, parent_version: int | None) -> None:
    # Regression (PR #640 H-1): nested subagent sessions with another cwd stopped plan and apply.
    directories = add_pi_subagent_sessions(home, parent_version)
    before = files(home)
    result = run(home, "plan")
    assert result.returncode == 0, result.stdout
    assert files(home) == before
    backup = tmp_path / "backup"
    result = run(home, "apply", "--backup-dir", str(backup))
    assert result.returncode == 0, result.stdout
    applied = files(home)
    old_sessions = {key: value for key, value in before.items() if key.startswith(SESSIONS)}
    assert {key: applied[key] for key in old_sessions} == old_sessions
    for old_dir, new_dir in directories.items():
        copied = {key.removeprefix(new_dir): value for key, value in applied.items() if key.startswith(new_dir)}
        originals = {key.removeprefix(old_dir): value for key, value in before.items() if key.startswith(old_dir)}
        assert copied.keys() == originals.keys()
        for name, original in originals.items():
            if not name.endswith(".jsonl"):
                assert copied[name] == original
                continue
            old_header, _, old_body = cast(bytes, original).partition(b"\n")
            new_header, _, new_body = cast(bytes, copied[name]).partition(b"\n")
            expected = json.loads(old_header)
            expected["cwd"] = PI_CWD[expected["cwd"]]
            assert json.loads(new_header) == expected
            assert new_body == old_body
    second = tmp_path / "second"
    result = run(home, "apply", "--backup-dir", str(second))
    assert result.returncode == 0, result.stdout
    assert files(home) == applied
    assert not second.exists()
    result = run(home, "restore", "--backup-dir", str(backup), "--apply")
    assert result.returncode == 0, result.stdout
    assert files(home) == before


def test_pi_directory_without_top_level_session_is_reported_not_copied(home: Path, tmp_path: Path) -> None:
    # The destination comes from the top-level session, never from nested subagent sessions.
    baseline = json_at_text(run(home, "plan").stdout)["notices"]
    put(
        home,
        SESSIONS + "--workspaces-maatlog-orphan--/parent/run-0/session.jsonl",
        pi_session(OLD + "/orphan", "child", 3),
    )
    result = run(home, "plan")
    assert result.returncode == 0, result.stdout
    assert len(cast(list[str], json_at_text(result.stdout)["notices"])) == len(cast(list[str], baseline)) + 1
    result = run(home, "apply", "--backup-dir", str(tmp_path / "backup"))
    assert result.returncode == 0, result.stdout
    assert not (home / SESSIONS / "--workspaces-agent-workspace-orphan--").exists()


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
