from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / "SKILL.md"


def extract_block(skill_text: str, marker: str) -> str:
    pattern = re.compile(r"```bash\n([ \t]*" + re.escape(marker) + r"\n.*?)\n[ \t]*```", re.DOTALL)
    match = pattern.search(skill_text)
    assert match is not None, f"{marker!r} bash block not found in skill"
    lines = match.group(1).splitlines()
    indents = [len(line) - len(line.lstrip(" ")) for line in lines if line.strip()]
    common = min(indents) if indents else 0
    return "\n".join(line[common:] for line in lines) + "\n"


def isolated_env(tmp_path: Path) -> dict[str, str]:
    return {
        **os.environ,
        "HOME": str(tmp_path / "home"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }


def make_merged_into_dev_x(tmp_path: Path) -> Path:
    (tmp_path / "home").mkdir()
    env = isolated_env(tmp_path)
    repo = tmp_path / "repo"
    origin = tmp_path / "origin.git"

    def git(cwd: Path, *args: str) -> str:
        return subprocess.run(
            ["git", "-c", "user.email=test@example.com", "-c", "user.name=Test", *args],
            cwd=cwd,
            env=env,
            check=True,
            text=True,
            capture_output=True,
        ).stdout.strip()

    git(tmp_path, "init", "--bare", "-b", "main", str(origin))
    git(tmp_path, "clone", str(origin), str(repo))
    git(repo, "commit", "--allow-empty", "-m", "Initial commit")
    git(repo, "push", "origin", "main")
    git(repo, "switch", "-c", "dev/x")
    git(repo, "push", "origin", "dev/x")
    git(repo, "switch", "-c", "feat/a")
    git(repo, "commit", "--allow-empty", "-m", "A1")
    a1 = git(repo, "rev-parse", "HEAD")
    git(repo, "push", "origin", "feat/a")
    git(repo, "switch", "dev/x")
    git(repo, "merge", "--no-ff", "-m", "M1", "feat/a")
    m1 = git(repo, "rev-parse", "HEAD")
    git(repo, "push", "origin", "dev/x")
    git(repo, "switch", "feat/a")
    git(repo, "commit", "--allow-empty", "-m", "A2")
    git(repo, "fetch", "origin")

    merged = [
        {
            "number": 7,
            "headRefName": "feat/a",
            "headRefOid": a1,
            "baseRefName": "dev/x",
            "mergeCommit": {"oid": m1},
            "isCrossRepository": False,
        }
    ]
    (tmp_path / "merged.json").write_text(json.dumps(merged), encoding="utf-8")
    (tmp_path / "open.json").write_text("[]", encoding="utf-8")
    return repo


def run_merge_evidence(shell: str, repo: Path, ref: str, branch: str) -> subprocess.CompletedProcess[str]:
    block = extract_block(SKILL.read_text(encoding="utf-8"), "# repo-cleanup-after-merge merge evidence")
    script = block + 'merge_evidence "$1" "$2" "$3" "$4" "$5"\n'
    flags = ["--noprofile", "--norc"] if shell == "bash" else ["-f"]
    return subprocess.run(
        [
            shell,
            *flags,
            "-c",
            script,
            "merge-evidence-test",
            str(repo),
            ref,
            branch,
            str(repo.parent / "merged.json"),
            str(repo.parent / "open.json"),
        ],
        cwd=repo,
        env=isolated_env(repo.parent),
        check=False,
        text=True,
        capture_output=True,
    )


@pytest.mark.parametrize("shell", ["bash", "zsh"])
def test_branch_with_commits_outside_the_pr_base_is_not_a_cleanup_candidate(tmp_path: Path, shell: str) -> None:
    repo = make_merged_into_dev_x(tmp_path)
    local = run_merge_evidence(shell, repo, "refs/heads/feat/a", "feat/a")
    remote = run_merge_evidence(shell, repo, "refs/remotes/origin/feat/a", "feat/a")
    assert local.returncode == 1, local.stderr
    assert remote.returncode == 0, remote.stderr
    assert json.loads(remote.stdout)["base"] == "dev/x"
