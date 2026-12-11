"""XRift 公式スキルの取得（.devcontainer/install-xrift-skills.bash、#1204）を、偽の npx で確かめる。

一時の Git リポジトリに、実際の .gitignore と取得スクリプトを写し、追跡しているスキルを 1 つ置く。
偽の npx は skills の `add --json` と同じ形の出力・配置・lock を、作業ディレクトリ（cwd）に作る。
ネットワーク・実 HOME・実 credential は使わない。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / ".devcontainer" / "install-xrift-skills.bash"
SKILLS = ("xrift-world", "xrift-sdk", "xrift-public-api")

FAKE_NPX = r"""#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
assert "add" in args and "--json" in args, args
names = [args[i + 1] for i, arg in enumerate(args) if arg == "-s"]
skip = set(filter(None, os.environ.get("FAKE_XRIFT_SKIP", "").split(",")))
content = os.environ["FAKE_XRIFT_CONTENT"]
commit = os.environ["FAKE_XRIFT_COMMIT"]
extra = os.environ.get("FAKE_XRIFT_EXTRA", "")
cwd = Path.cwd()
installed = []
lock = {"version": 2, "skills": {}}
for name in names:
    if name in skip:
        continue
    body = cwd / ".agents" / "skills" / name
    (body / "references").mkdir(parents=True)
    (body / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {content}\n---\n{content}\n")
    if extra:
        (body / "references" / extra).write_text(content)
    link = cwd / ".claude" / "skills" / name
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(f"../../.agents/skills/{name}")
    lock["skills"][name] = {"source": "WebXR-JP/xrift-skills", "commit": commit, "sourceType": "github"}
    installed.append({"name": name, "status": "installed", "source": "WebXR-JP/xrift-skills", "ref": None})
(cwd / "skills-lock.json").write_text(json.dumps(lock))
print(json.dumps(installed))
"""


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def workspace(tmp_path: Path) -> Path:
    """実際の .gitignore と取得スクリプトを持ち、追跡しているスキル sample がある一時の checkout。"""
    root = tmp_path / "workspace"
    (root / ".devcontainer").mkdir(parents=True)
    shutil.copy2(SCRIPT, root / ".devcontainer" / SCRIPT.name)
    shutil.copy2(SCRIPT.with_name("tool-releases.bash"), root / ".devcontainer")
    shutil.copy2(REPO_ROOT / ".gitignore", root / ".gitignore")
    sample = root / ".agents" / "skills" / "sample"
    sample.mkdir(parents=True)
    (sample / "SKILL.md").write_text("---\nname: sample\ndescription: 追跡しているスキル\n---\n")
    (root / ".claude" / "skills").mkdir(parents=True)
    (root / ".claude" / "skills" / "sample").symlink_to("../../.agents/skills/sample")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "init")
    return root


def run_install(root: Path, tmp_path: Path, **fake: str) -> subprocess.CompletedProcess[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    curl = bin_dir / "curl"
    curl.write_text("""#!/bin/sh
echo '{"name":"skills","version":"2.4.0"}'
""")
    curl.chmod(0o755)
    npx = bin_dir / "npx"
    npx.write_text(FAKE_NPX)
    npx.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": str(home / "gitconfig"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "LANG": "C.UTF-8",
        **{f"FAKE_XRIFT_{key.upper()}": value for key, value in fake.items()},
    }
    return subprocess.run(
        ["bash", str(root / ".devcontainer" / SCRIPT.name)], cwd=root, env=env, capture_output=True, text=True
    )


def recorded_commits(root: Path) -> set[str]:
    lock = json.loads((root / "xrift-skills-lock.json").read_text())
    return {lock["skills"][name]["commit"] for name in SKILLS}


def test_first_install_then_update_replaces_previous_skills(tmp_path: Path) -> None:
    root = workspace(tmp_path)
    old, new = "a" * 40, "b" * 40

    first = run_install(root, tmp_path, content="old-version", commit=old, extra="old-only.md")
    assert first.returncode == 0, first.stderr
    second = run_install(root, tmp_path, content="new-version", commit=new)

    assert second.returncode == 0, second.stderr
    assert new in second.stdout
    for name in SKILLS:
        assert "new-version" in (root / ".claude" / "skills" / name / "SKILL.md").read_text()
        assert not (root / ".agents" / "skills" / name / "references" / "old-only.md").exists()
    assert recorded_commits(root) == {new}
    assert git(root, "status", "--porcelain", "--untracked-files=all") == ""


def test_partial_download_is_not_reported_as_update(tmp_path: Path) -> None:
    root = workspace(tmp_path)
    old = "a" * 40
    assert run_install(root, tmp_path, content="old-version", commit=old).returncode == 0

    result = run_install(root, tmp_path, content="new-version", commit="b" * 40, skip="xrift-sdk")

    assert result.returncode != 0
    assert "Updated" not in result.stdout
    for name in SKILLS:
        assert "old-version" in (root / ".agents" / "skills" / name / "SKILL.md").read_text()
    assert recorded_commits(root) == {old}


def test_tracked_path_at_a_destination_is_left_untouched(tmp_path: Path) -> None:
    root = workspace(tmp_path)
    tracked = root / ".claude" / "skills" / "xrift-world"
    tracked.write_text("tracked by the workspace\n")
    git(root, "add", "-f", ".claude/skills/xrift-world")
    git(root, "commit", "-qm", "track a destination")

    result = run_install(root, tmp_path, content="new-version", commit="b" * 40)

    assert result.returncode != 0
    assert "Updated" not in result.stdout
    assert tracked.read_text() == "tracked by the workspace\n"
    assert git(root, "status", "--porcelain", "--untracked-files=all") == ""
