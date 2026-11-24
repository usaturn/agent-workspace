import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools.test_support.repos import create_workspace

TESTS = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("repo_create_tests", TESTS / "test_create_repo.py")
assert SPEC is not None and SPEC.loader is not None
repo_create_tests = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = repo_create_tests
SPEC.loader.exec_module(repo_create_tests)


def test_failed_template_generation_stops_before_the_create_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 公式テンプレートの生成に失敗したら、初回 commit を作らず、リポジトリの作成（取り消せない push の前）に進まない。
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # 偽の xrift が実際に呼ばれたことをマーカーで確かめる（uv が無い・生成スクリプトが壊れている、で通らないように）。
    marker = tmp_path / "xrift-called"
    fake = bin_dir / "xrift"
    fake.write_text("#!/bin/sh\ntouch \"$MARKER\"\necho 'template download failed' >&2\nexit 1\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("MARKER", str(marker))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    work = tmp_path / "work"
    work.mkdir()
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--quiet", "--bare", str(remote)], check=True)
    gh = repo_create_tests.FakeGh()
    code, out = repo_create_tests.create_repo.execute(
        ["--name", "new-world", "--visibility", "private", "--kind", "xrift-world", "--work-dir", str(work)],
        gh=gh,
        push_url=str(remote),
        workspace_root=create_workspace(tmp_path / "workspace", projects=()).root,
    )
    assert marker.exists()
    assert code == 1 and out["stage"] == "generate", out
    assert not (work / "repo").exists(follow_symlinks=False)
    assert [call for call in gh.calls if "POST" in call] == []


# XRift CLI は新しい版があると、更新通知を版の前に標準出力へ出す（@xrift/cli 0.26.0 の version-check.js）。
FAKE_XRIFT_WITH_UPDATE_NOTICE = """#!/bin/sh
if [ "$1" = "--version" ]; then
  printf '\\n━━━━━━━━\\n  A new version of XRift CLI is available!\\n  Current version: 0.26.0\\n'
  printf '  Latest version: 0.27.0\\n━━━━━━━━\\n\\n0.26.0\\n'
  exit 0
fi
mkdir -p "$3"
printf '{"name": "x"}\\n' > "$3/package.json"
printf '{"world": {}}\\n' > "$3/xrift.json"
printf '# template\\n' > "$3/README.md"
printf 'node_modules\\n' > "$3/.gitignore"
"""


def test_update_notice_does_not_corrupt_the_recorded_cli_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 更新通知が混ざっても、生成したリポジトリの記録には版の行だけが入る（黙って通知込みの版を記録しない）。
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "xrift"
    fake.write_text(FAKE_XRIFT_WITH_UPDATE_NOTICE)
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Repo Create Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "repo-create@example.invalid")
    work = tmp_path / "work"
    work.mkdir()
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--quiet", "--bare", str(remote)], check=True)
    code, out = repo_create_tests.create_repo.execute(
        ["--name", "new-world", "--visibility", "private", "--kind", "xrift-world", "--work-dir", str(work)],
        gh=repo_create_tests.FakeGh(),
        push_url=str(remote),
        workspace_root=create_workspace(tmp_path / "workspace", projects=()).root,
    )
    assert code == 0, out
    record = json.loads((work / "repo" / "scripts" / "template-assets.json").read_text(encoding="utf-8"))
    assert record["cli"] == "0.26.0"
