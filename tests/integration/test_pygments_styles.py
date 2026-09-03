"""パレット追従のシンタックスハイライト（Theme API 1.6）。

パレット CSS そのものの契約は tests/integration/test_palettes.py が持つ。
ここは Pygments スタイルの解決と、書き出される CSS の切り替わりだけを見る。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import ProjectFactory

from maatlog.theme_api import resolve_pygments_style

_FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
_THEME_FIXTURE_PREFIX = f"import sys\nsys.path.insert(0, {str(_FIXTURES_DIR)!r})\n"
_THEME_FIXTURE_EXTENSIONS = ("maatlog_theme_fixtures",)

PROJECT = {"about.rst": "About\n=====\n\nBody text.\n"}


@pytest.mark.parametrize(
    ("palette", "expected"),
    [
        (None, "github-dark"),
        ("indigo", "github-dark"),
        ("github", "github-dark"),
        ("solarized", "solarized-dark"),
        ("nord", "nord-darker"),
        ("neon", "dracula"),
    ],
)
def test_resolved_style_follows_the_selected_palette(
    make_project: ProjectFactory, palette: str | None, expected: str
) -> None:
    config = {} if palette is None else {"maatlog_palette": palette}
    result = make_project(files=PROJECT, config=config).build()

    assert resolve_pygments_style(result.app) == expected


def test_an_explicit_conf_py_style_keeps_maatlog_out(make_project: ProjectFactory) -> None:
    # 作者の明示的な選択は丸ごと勝たせる。片方だけ上書きして対を壊さない。
    result = make_project(
        files=PROJECT,
        config={"maatlog_palette": "solarized", "pygments_style": "monokai"},
    ).build()

    assert resolve_pygments_style(result.app) is None


def test_a_palette_unaware_theme_resolves_no_style(make_project: ProjectFactory) -> None:
    result = make_project(
        files=PROJECT,
        theme="standalone",
        extensions=_THEME_FIXTURE_EXTENSIONS,
        conf_py_prefix=_THEME_FIXTURE_PREFIX,
    ).build()

    assert resolve_pygments_style(result.app) is None
