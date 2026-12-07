import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tools.test_support.repos import create_workspace

TESTS = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("repo_create_tests", TESTS / "test_create_repo.py")
assert SPEC is not None and SPEC.loader is not None
repo_create_tests = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = repo_create_tests
SPEC.loader.exec_module(repo_create_tests)


def _plugin_capable_resoloop() -> str | None:
    resoloop = shutil.which("resoloop")
    if resoloop is None:
        return None
    result = subprocess.run([resoloop, "help"], capture_output=True, text=True, check=False)
    return resoloop if "plugin install" in result.stdout else None


def test_workspace_files_do_not_enter_the_installed_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # ワークスペース用の symlink・生成物を置いた plugin の checkout を導入しても、package に黙って入らない。
    resoloop = _plugin_capable_resoloop()
    if resoloop is None:
        pytest.skip("plugin に対応した resoloop がありません")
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
        ["--name", "demo-plugin", "--visibility", "private", "--kind", "plugin", "--work-dir", str(work)],
        gh=repo_create_tests.FakeGh(),
        push_url=str(remote),
        workspace_root=create_workspace(tmp_path / "workspace", projects=()).root,
    )
    assert code == 0, out
    repo = work / "repo"
    workspace_files = [
        ".claude/skills/demo",
        ".claude/settings.local.json",
        ".agents/skills/demo/SKILL.md",
        ".venv/bin/python",
        "__pycache__/m.cpython-314.pyc",
        "bin/__pycache__/m.cpython-314.pyc",
    ]
    (repo / ".claude/skills").mkdir(parents=True)
    (repo / ".claude/skills/demo").symlink_to("../../skills/plugin-guide")
    (repo / ".claude/settings.local.json").write_text("{}\n")
    (repo / ".agents/skills/demo").mkdir(parents=True)
    (repo / ".agents/skills/demo/SKILL.md").write_text("# demo\n")
    (repo / ".venv/bin").mkdir(parents=True)
    (repo / ".venv/bin/python").symlink_to(sys.executable)
    for pyc in ("__pycache__", "bin/__pycache__"):
        (repo / pyc).mkdir()
        (repo / pyc / "m.cpython-314.pyc").write_bytes(b"\0")
    consumer = tmp_path / "consumer"
    subprocess.run([resoloop, "init", str(consumer)], check=True, capture_output=True)
    install = subprocess.run(
        [resoloop, "plugin", "install", str(repo), "--project", str(consumer)], capture_output=True, text=True
    )
    assert install.returncode == 0, install.stdout + install.stderr
    package = consumer / ".resoloop/plugins/demo-plugin/package"
    assert (package / "resoloop-plugin.json").is_file()
    assert [path for path in workspace_files if (package / path).exists(follow_symlinks=False)] == []


def test_distributed_skill_name_stays_a_yaml_string(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 先頭の resonite- を除いた名前が YAML の特殊な語（true など）でも、生成は成功するので、
    # frontmatter の name が manifest と違う型のまま黙って配布されないことを確かめる。
    if _plugin_capable_resoloop() is None:
        pytest.skip("plugin に対応した resoloop がありません")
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
        ["--name", "resonite-true", "--visibility", "private", "--kind", "plugin", "--work-dir", str(work)],
        gh=repo_create_tests.FakeGh(),
        push_url=str(remote),
        workspace_root=create_workspace(tmp_path / "workspace", projects=()).root,
    )
    assert code == 0, out
    repo = work / "repo"
    manifest = json.loads((repo / "resoloop-plugin.json").read_text(encoding="utf-8"))
    frontmatter = (repo / "skills/plugin-guide/SKILL.md").read_text(encoding="utf-8").split("---")[1]
    assert yaml.safe_load(frontmatter)["name"] == manifest["skills"][0]["name"]
