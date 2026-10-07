from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
SKILL = REPO_ROOT / ".agents/skills/version-export/SKILL.md"
PUBLIC_REPO = "usaturn/maatlog"
# `--repo usaturn/maatlog-poc`（親）を公開リポジトリと取り違えないよう、名前の後ろの続きを許さない。
PUBLIC_REPO_FLAG = re.compile(rf"--repo {re.escape(PUBLIC_REPO)}(?![\w.-])")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def bash_blocks(content: str) -> list[str]:
    return re.findall(r"```bash\n(.*?)\n?```", content, re.DOTALL)


def extract_block(skill_text: str, marker: str) -> str:
    """Extract the fenced bash block whose first line is the marker comment."""
    pattern = re.compile(r"```bash\n(" + re.escape(marker) + r"\n.*?)\n```", re.DOTALL)
    match = pattern.search(skill_text)
    assert match is not None, f"{marker!r} bash block not found in skill"
    return match.group(1) + "\n"


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.email=test@example.com", "-c", "user.name=test", *args],
        cwd=cwd,
        check=check,
        text=True,
        capture_output=True,
    )


def build_public_clone(tmp_path: Path) -> Path:
    """A parent dir whose public/ is a clone of a local bare remote."""
    seed = tmp_path / "seed"
    seed.mkdir()
    _git(seed, "init", "-b", "main")
    (seed / "pyproject.toml").write_text('[project]\nname = "maatlog"\nversion = "1.0.0"\n', encoding="utf-8")
    _git(seed, "add", "pyproject.toml")
    _git(seed, "commit", "-m", "init public")
    remote = tmp_path / "public-remote.git"
    _git(seed, "init", "--bare", str(remote))
    _git(seed, "remote", "add", "origin", str(remote))
    _git(seed, "push", "-u", "origin", "main")

    parent = tmp_path / "parent"
    parent.mkdir()
    subprocess.run(
        ["git", "clone", str(remote), str(parent / "public")],
        check=True,
        text=True,
        capture_output=True,
    )
    return parent


def run_guard(parent: Path, snippet: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-c", f"set -uo pipefail\n{snippet}"],
        cwd=parent,
        env={**os.environ, **env},
        text=True,
        capture_output=True,
        check=False,
    )


def test_gh_calls_in_code_blocks_target_the_public_repository() -> None:
    """Every gh call that reads or changes a PR, a release, a run, or the API is pinned to the public repository."""
    calls = [
        line
        for block in bash_blocks(read(SKILL))
        for line in block.splitlines()
        if re.search(r"\bgh (pr|release|run|api)\b", line)
    ]
    assert calls
    for line in calls:
        assert PUBLIC_REPO_FLAG.search(line), line


def test_public_ci_gate_uses_public_repo(tmp_path: Path) -> None:
    """A stub gh records every call; the CI gate must query the public repo and watch its checks."""
    snippet = extract_block(read(SKILL), "# version-export public CI gate")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "gh.log"
    stub = bin_dir / "gh"
    stub.write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$*" >> "{log}"\nexit 0\n', encoding="utf-8")
    stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "PR_NUMBER": "12"}
    result = subprocess.run(
        ["bash", "-c", f"set -uo pipefail\n{snippet}"],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    calls = log.read_text(encoding="utf-8").splitlines()
    assert calls, "CI gate must call gh"
    for call in calls:
        assert PUBLIC_REPO_FLAG.search(call), call
    assert any("checks" in call and "--watch" in call for call in calls)


def test_tag_guard_stops_on_existing_tag(tmp_path: Path) -> None:
    content = read(SKILL)
    snippet = extract_block(content, "# version-export tag guard")
    parent = build_public_clone(tmp_path)
    sha = _git(parent / "public", "rev-parse", "origin/main").stdout.strip()

    ok = run_guard(parent, snippet, {"VERSION": "9.9.9", "RELEASE_SHA": sha})
    assert ok.returncode == 0, ok.stderr

    remote = tmp_path / "public-remote.git"
    _git(remote, "tag", "v9.9.9", "main")
    blocked = run_guard(parent, snippet, {"VERSION": "9.9.9", "RELEASE_SHA": sha})
    assert blocked.returncode != 0
    assert "already exists" in blocked.stderr


def test_tag_guard_stops_when_main_moved(tmp_path: Path) -> None:
    content = read(SKILL)
    snippet = extract_block(content, "# version-export tag guard")
    parent = build_public_clone(tmp_path)
    sha = _git(parent / "public", "rev-parse", "origin/main").stdout.strip()

    # Advance public main after the merge SHA was recorded.
    seed = tmp_path / "seed"
    (seed / "pyproject.toml").write_text('[project]\nname = "maatlog"\nversion = "1.0.1"\n', encoding="utf-8")
    _git(seed, "add", "pyproject.toml")
    _git(seed, "commit", "-m", "move main")
    _git(seed, "push", "origin", "main")

    blocked = run_guard(parent, snippet, {"VERSION": "9.9.9", "RELEASE_SHA": sha})
    assert blocked.returncode != 0
    assert "moved" in blocked.stderr
