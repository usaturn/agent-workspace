"""projects.toml の検証と、clone・規則ファイルの場所の決め方を確かめる。"""

import subprocess
from pathlib import Path

import pytest

from tools.workspace import WorkspaceError, load_registry, parse_registry

VALID = """\
schema_version = 1

[workspace]
repo = "usaturn/maatlog-poc"
verify = "./scripts/ci/verify-devenv.sh"
ci_required = false

[projects.maatlog]
repo = "usaturn/maatlog"
path = "public"
verify = "./scripts/ci/verify.sh"
release = true

[projects.wabun]
repo = "usaturn/wabun-rst-ulint"
verify = "./scripts/ci/verify.sh"
"""


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "commit", "-q", "--allow-empty", "-m", "init")
    return root.resolve()


def test_defaults_are_the_safe_side() -> None:
    wabun = parse_registry(VALID).projects["wabun"]
    assert (wabun.ci_required, wabun.release, wabun.path) == (True, False, None)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("[projects.wabun]", "[projects.Wabun]"),
        ("[projects.wabun]", "[projects.-wabun]"),
        ('repo = "usaturn/wabun-rst-ulint"', 'repo = "Usaturn/MaatLog"'),
        ('repo = "usaturn/wabun-rst-ulint"', 'repo = "usaturn/maatlog-poc"'),
        ('repo = "usaturn/wabun-rst-ulint"', 'repo = "usaturn"'),
        ('path = "public"', 'path = "../public"'),
        ('path = "public"', 'path = "/public"'),
        ('path = "public"', 'path = "a//b"'),
        ('path = "public"', 'path = "./public"'),
        ('path = "public"', 'path = "public/"'),
        ('path = "public"', 'path = "projects/wabun"'),
        ("[projects.wabun]", "[projects.maatlog-poc]"),
        ("release = true", 'release = "true"'),
        ("release = true", "released = true"),
        ("schema_version = 1", "schema_version = 2"),
        ('verify = "./scripts/ci/verify.sh"\nrelease', 'verify = ""\nrelease'),
    ],
)
def test_rejects_invalid_registry(old: str, new: str) -> None:
    assert old in VALID
    with pytest.raises(WorkspaceError):
        parse_registry(VALID.replace(old, new, 1))


@pytest.mark.parametrize("text", ["", "schema_version = 1\n", "not toml ==="])
def test_rejects_missing_workspace_or_broken_toml(text: str) -> None:
    with pytest.raises(WorkspaceError):
        parse_registry(text)


def test_paths_resolve_against_main_worktree_and_rules_against_registry(repo: Path) -> None:
    (repo / "projects.toml").write_text(VALID, encoding="utf-8")
    workspace, maatlog, wabun = load_registry(repo / "projects.toml").entries
    assert (workspace.kind, workspace.name, workspace.path, workspace.rules) == (
        "workspace",
        "maatlog-poc",
        repo,
        None,
    )
    assert (workspace.ci_required, workspace.release) == (False, False)
    assert (maatlog.kind, maatlog.path, maatlog.release) == ("project", repo / "public", True)
    assert maatlog.rules == repo / ".agents/projects/maatlog.md"
    assert wabun.path == repo / "projects/wabun"


def test_registry_in_linked_worktree_points_at_main_worktree_clones(repo: Path, tmp_path: Path) -> None:
    linked = tmp_path / "linked"
    _git(repo, "worktree", "add", "-q", "--detach", str(linked))
    (linked / "projects.toml").write_text(VALID, encoding="utf-8")
    registry = load_registry(linked / "projects.toml")
    maatlog = registry.find_name("maatlog")
    assert maatlog is not None
    assert maatlog.path == repo / "public"
    assert maatlog.rules == linked.resolve() / ".agents/projects/maatlog.md"


def test_bom_and_crlf_are_accepted(repo: Path) -> None:
    (repo / "projects.toml").write_bytes(b"\xef\xbb\xbf" + VALID.replace("\n", "\r\n").encode())
    assert load_registry(repo / "projects.toml").find_name("maatlog") is not None


def test_lookup_ignores_case_and_unregistered_repository_needs_ci(repo: Path) -> None:
    (repo / "projects.toml").write_text(VALID, encoding="utf-8")
    registry = load_registry(repo / "projects.toml")
    found = registry.find_repo("USATURN/MAATLOG")
    assert found is not None and found.repo == "usaturn/maatlog"
    assert registry.ci_required("usaturn/maatlog-poc") is False
    assert registry.ci_required("usaturn/maatlog") is True
    assert registry.ci_required("other/repo") is True


def test_missing_file_or_registry_outside_git_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(WorkspaceError):
        load_registry(tmp_path / "missing.toml")
    outside = tmp_path / "plain"
    outside.mkdir()
    (outside / "projects.toml").write_text(VALID, encoding="utf-8")
    with pytest.raises(WorkspaceError):
        load_registry(outside / "projects.toml")


@pytest.mark.parametrize("encoding", ["utf-16", "shift_jis"])
def test_non_utf8_registry_is_an_error(repo: Path, encoding: str) -> None:
    (repo / "projects.toml").write_bytes(VALID.replace("maatlog", "日本語").encode(encoding))
    with pytest.raises(WorkspaceError):
        load_registry(repo / "projects.toml")


def test_setup_defaults_to_empty_and_keeps_argv() -> None:
    text = VALID.replace(
        "release = true\n", 'release = true\nsetup = [["uv", "run", "--locked", "x"], ["sh", "-c", "echo a b > x"]]\n'
    )
    parsed = parse_registry(text)
    assert parsed.projects["wabun"].setup == []
    assert parsed.projects["maatlog"].setup == [["uv", "run", "--locked", "x"], ["sh", "-c", "echo a b > x"]]


@pytest.mark.parametrize(
    "setup",
    ["setup = [[]]", 'setup = [[""]]', 'setup = ["uv"]', "setup = [[1]]", 'setup = "uv run"'],
)
def test_setup_rejects_malformed_argv(setup: str) -> None:
    with pytest.raises(WorkspaceError):
        parse_registry(VALID.replace("release = true\n", f"release = true\n{setup}\n"))


def test_setup_is_not_accepted_for_the_workspace() -> None:
    with pytest.raises(WorkspaceError):
        parse_registry(VALID.replace("ci_required = false\n", 'ci_required = false\nsetup = [["x"]]\n', 1))


def test_loaded_entry_carries_setup_but_json_does_not(repo: Path) -> None:
    path = repo / "projects.toml"
    path.write_text(VALID.replace("release = true\n", 'release = true\nsetup = [["a", "b"]]\n'), encoding="utf-8")
    registry = load_registry(path)
    maatlog = registry.find_name("maatlog")
    workspace = registry.entries[0]
    assert maatlog is not None and maatlog.setup == (("a", "b"),)
    assert workspace.setup == ()
    assert "setup" not in maatlog.to_json()
