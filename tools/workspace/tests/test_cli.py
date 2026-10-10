"""python -m tools.workspace の list・which・show を、実際の git の checkout で確かめる。"""

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tools.test_support.registry import point_origin, write_registry
from tools.test_support.repos import SubmoduleState, create_owned_worktree, create_parent_repo
from tools.workspace.cli import main

REPO_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Workspace:
    root: Path
    registry: Path


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def _registry_at(path: Path) -> Path:
    return write_registry(
        path,
        workspace_repo="usaturn/maatlog-poc",
        projects={"maatlog": {"repo": "usaturn/maatlog", "path": "public", "verify": "./scripts/ci/verify.sh"}},
    )


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    parent = create_parent_repo(tmp_path / "repos", submodule_state=SubmoduleState.PINNED)
    root = parent.root.resolve()
    point_origin(root, github_repo="usaturn/maatlog-poc")
    point_origin(root / "public", github_repo="usaturn/maatlog")
    return Workspace(root, _registry_at(root / "projects.toml"))


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, Any, str]:
    code = main(list(argv))
    captured = capsys.readouterr()
    return code, json.loads(captured.out) if code == 0 else None, captured.err


def test_which_main_worktree_and_subdirectory(workspace: Workspace, capsys: pytest.CaptureFixture[str]) -> None:
    for target in (workspace.root, workspace.root / "tools"):
        code, payload, _ = run(capsys, "--registry", str(workspace.registry), "which", str(target))
        assert code == 0
        assert (payload["kind"], payload["name"], payload["repo"]) == (
            "workspace",
            "maatlog-poc",
            "usaturn/maatlog-poc",
        )
        assert payload["checkout"] == payload["path"] == str(workspace.root)
        assert payload["rules"] is None


def test_which_feature_worktree_reports_main_worktree_as_path(
    workspace: Workspace, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    owned = create_owned_worktree(workspace.root, tmp_path / "owned").resolve()
    code, payload, _ = run(capsys, "--registry", str(workspace.registry), "which", str(owned))
    assert code == 0
    assert (payload["kind"], payload["checkout"], payload["path"]) == ("workspace", str(owned), str(workspace.root))


def test_which_registered_clone_and_its_worktree_elsewhere(
    workspace: Workspace, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    public = workspace.root / "public"
    elsewhere = tmp_path / "elsewhere" / "wt"
    _git(public, "worktree", "add", "-q", "--detach", str(elsewhere))
    for target, checkout in ((public, public), (elsewhere, elsewhere.resolve())):
        code, payload, _ = run(capsys, "--registry", str(workspace.registry), "which", str(target))
        assert code == 0
        assert (payload["kind"], payload["name"], payload["path"]) == ("project", "maatlog", str(public))
        assert payload["checkout"] == str(checkout)
        assert payload["rules"] == str(workspace.root / ".agents/projects/maatlog.md")
        assert (payload["verify"], payload["ci_required"], payload["release"]) == (
            "./scripts/ci/verify.sh",
            True,
            False,
        )


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/usaturn/maatlog",
        "https://github.com/usaturn/maatlog/",
        "git@github.com:usaturn/maatlog.git",
        "ssh://git@github.com/usaturn/maatlog.git",
        "https://github.com/Usaturn/MaatLog.git",
    ],
)
def test_which_accepts_url_forms(
    workspace: Workspace, tmp_path: Path, capsys: pytest.CaptureFixture[str], url: str
) -> None:
    other = tmp_path / "other"
    _git(tmp_path, "init", "-q", str(other))
    _git(other, "remote", "add", "origin", url)
    code, payload, _ = run(capsys, "--registry", str(workspace.registry), "which", str(other))
    assert code == 0 and payload["name"] == "maatlog"


@pytest.mark.parametrize("url", [None, "https://github.com/other/repo.git", "https://gitlab.com/usaturn/maatlog.git"])
def test_which_stops_on_unregistered_or_missing_origin(
    workspace: Workspace, tmp_path: Path, capsys: pytest.CaptureFixture[str], url: str | None
) -> None:
    other = tmp_path / "other"
    _git(tmp_path, "init", "-q", str(other))
    if url is not None:
        _git(other, "remote", "add", "origin", url)
    code, _, err = run(capsys, "--registry", str(workspace.registry), "which", str(other))
    assert code == 2 and err.startswith("workspace: ")


def test_which_does_not_print_credentials_of_non_github_origin(
    workspace: Workspace, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = tmp_path / "other"
    _git(tmp_path, "init", "-q", str(other))
    _git(other, "remote", "add", "origin", "https://user:s3cr3t-token@gitlab.example/usaturn/maatlog.git")
    code, _, err = run(capsys, "--registry", str(workspace.registry), "which", str(other))
    assert code == 2 and err.startswith("workspace: ")
    assert "s3cr3t-token" not in err and "gitlab.example" in err


def test_which_rejects_missing_path_and_uses_parent_of_file(
    workspace: Workspace, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(capsys, "--registry", str(workspace.registry), "which", str(tmp_path / "missing"))
    assert code == 2 and err.startswith("workspace: ")
    code, payload, _ = run(
        capsys, "--registry", str(workspace.registry), "which", str(workspace.root / "public/README.md")
    )
    assert code == 0 and payload["name"] == "maatlog"


def test_registry_in_feature_worktree_resolves_clone_in_main_worktree(
    workspace: Workspace, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    owned = create_owned_worktree(workspace.root, tmp_path / "owned").resolve()
    registry = _registry_at(owned / "projects.toml")
    code, payload, _ = run(capsys, "--registry", str(registry), "which", str(workspace.root / "public"))
    assert code == 0
    assert payload["path"] == str(workspace.root / "public")
    assert payload["rules"] == str(owned / ".agents/projects/maatlog.md")


def test_show_and_list(workspace: Workspace, capsys: pytest.CaptureFixture[str]) -> None:
    for key in ("maatlog", "usaturn/maatlog", "USATURN/MAATLOG"):
        code, payload, _ = run(capsys, "--registry", str(workspace.registry), "show", key)
        assert code == 0 and payload["name"] == "maatlog"
        assert "checkout" not in payload
    code, payload, _ = run(capsys, "--registry", str(workspace.registry), "list")
    assert code == 0
    assert [item["name"] for item in payload] == ["maatlog-poc", "maatlog"]
    for key in ("unknown", "other/repo"):
        code, _, err = run(capsys, "--registry", str(workspace.registry), "show", key)
        assert code == 2 and err.startswith("workspace: ")


@pytest.mark.parametrize("argv", [["list"], ["show", "maatlog"], ["which", "."]])
def test_invalid_registry_stops_every_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    bad = tmp_path / "projects.toml"
    bad.write_text("schema_version = 2\n", encoding="utf-8")
    code, _, err = run(capsys, "--registry", str(bad), *argv)
    assert code == 2 and err.startswith("workspace: ")


def test_module_entry_point(workspace: Workspace) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "tools.workspace", "--registry", str(workspace.registry), "show", "maatlog"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["repo"] == "usaturn/maatlog"
