"""projects.toml の検証が、作業を別の登録先・ワークスペースの外へ振り替える一覧を拒否することを確かめる。"""

import pytest

from tools.workspace import WorkspaceError, parse_registry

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
    parse_registry(VALID)  # 対照: 書き換える前の一覧は通る
    assert old in VALID
    with pytest.raises(WorkspaceError):
        parse_registry(VALID.replace(old, new, 1))
