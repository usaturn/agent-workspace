from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ROOT_ENTRIES = (
    ".agents",
    ".claude",
    ".codex",
    ".devcontainer",
    ".mcp.json",
    "CLAUDE.md",
    "opencode.json",
)


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, text=True, capture_output=True
    ).stdout.strip()


def test_root_entries_are_tracked_real_files() -> None:
    for relative in ROOT_ENTRIES:
        path = ROOT / relative
        assert path.exists(), relative
        assert not path.is_symlink(), relative
        git("ls-files", "--error-unmatch", relative)


def test_devenv_submodule_remains_pinned() -> None:
    mode, kind, oid, name = git("ls-tree", "HEAD", "devenv").split()
    assert (mode, kind, name) == ("160000", "commit", "devenv")
    assert len(oid) == 40


def test_old_devenv_drift_hook_is_absent() -> None:
    settings = json.loads((ROOT / ".claude/settings.json").read_text())
    assert "check-gitlink-drift.sh" not in json.dumps(settings)


def test_restructure_backup_is_ignored_by_tracked_rules() -> None:
    completed = subprocess.run(
        ["git", "check-ignore", "-q", ".restructure-backup/probe.bundle"],
        cwd=ROOT,
        check=False,
    )
    assert completed.returncode == 0
    assert "/.restructure-backup/" in (ROOT / ".gitignore").read_text()
