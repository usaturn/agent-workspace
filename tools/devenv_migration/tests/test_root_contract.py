from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ROOT_ENTRIES = (
    "AGENTS.md",
    ".agents",
    ".claude",
    ".codex",
    ".devcontainer",
    ".mcp.json",
    "CLAUDE.md",
    "opencode.json",
)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, text=True, capture_output=True).stdout.strip()


def test_root_entries_are_tracked_real_files() -> None:
    for relative in ROOT_ENTRIES:
        path = ROOT / relative
        assert path.exists(), relative
        assert not path.is_symlink(), relative
        git("ls-files", "--error-unmatch", relative)


def test_legacy_devenv_gitlink_is_absent() -> None:
    completed = subprocess.run(
        ["git", "ls-files", "--error-unmatch", "devenv"],
        cwd=ROOT,
        check=False,
        text=True,
        capture_output=True,
    )
    assert completed.returncode != 0
    modules = (ROOT / ".gitmodules").read_text()
    assert 'submodule "devenv"' not in modules
    assert 'submodule "public"' in modules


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


OPERATIONAL_ROOTS = (
    "AGENTS.md",
    ".agents",
    ".claude",
    ".codex",
    ".devcontainer",
    ".mcp.json",
    "CLAUDE.md",
    "opencode.json",
)


def test_operational_config_has_no_legacy_devenv_path() -> None:
    forbidden = (
        "./devenv/",
        "/workspaces/maatlog/devenv/",
        "devenv/scripts/check-gitlink-drift.sh",
    )
    findings: list[str] = []
    for relative in OPERATIONAL_ROOTS:
        path = ROOT / relative
        candidates = [path] if path.is_file() else path.rglob("*")
        for candidate in candidates:
            if not candidate.is_file():
                continue
            try:
                text = candidate.read_text()
            except UnicodeDecodeError:
                continue
            for needle in forbidden:
                if needle in text:
                    findings.append(f"{candidate.relative_to(ROOT)}: {needle}")
    assert findings == []


def test_devenv_project_and_workspace_readme_are_tracked() -> None:
    for relative in (
        "tools/devenv/pyproject.toml",
        "tools/devenv/uv.lock",
        "scripts/ci/verify-devenv.sh",
        "README.md",
    ):
        assert (ROOT / relative).is_file()
        git("ls-files", "--error-unmatch", relative)
