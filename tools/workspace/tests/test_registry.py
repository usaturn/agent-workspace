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


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('repo = "usaturn/wabun-rst-ulint"', 'repo = "Usaturn/MaatLog"'),
        ('repo = "usaturn/wabun-rst-ulint"', 'repo = "usaturn/maatlog-poc"'),
        ('path = "public"', 'path = "../public"'),
        ('path = "public"', 'path = "/public"'),
        ("[projects.wabun]", "[projects.maatlog-poc]"),
    ],
    ids=["repo-differs-only-in-case", "repo-of-workspace", "path-with-dotdot", "absolute-path", "name-of-workspace"],
)
def test_rejects_registry_that_routes_work_elsewhere(old: str, new: str) -> None:
    assert old in VALID
    with pytest.raises(WorkspaceError):
        parse_registry(VALID.replace(old, new, 1))


def test_unregistered_repository_and_unspecified_ci_require_ci(repo: Path) -> None:
    (repo / "projects.toml").write_text(VALID, encoding="utf-8")
    registry = load_registry(repo / "projects.toml")
    assert registry.ci_required("usaturn/maatlog-poc") is False  # ci_required = false の登録先だけを免除する（対照）
    assert registry.ci_required("usaturn/maatlog") is True  # ci_required を書かない登録先
    assert registry.ci_required("other/repo") is True  # 一覧に無いリポジトリ
