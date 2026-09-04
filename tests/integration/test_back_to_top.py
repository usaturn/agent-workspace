"""Issue #61: Back to Top のマークアップ、CSS 契約、runtime 登録。"""

from __future__ import annotations

import pytest
from conftest import HtmlPage, ProjectFactory

BACK_TO_TOP_PROJECT = {
    "about.rst": "About\n=====\n\nA plain page.\n",
}


def _html(make_project: ProjectFactory, theme: str, page: str = "about.html") -> HtmlPage:
    return make_project(files=BACK_TO_TOP_PROJECT, theme=theme).build().html(page)


@pytest.mark.parametrize("theme", ["maatlog-base", "maatlog-default"])
def test_page_ships_exactly_one_back_to_top_button(make_project: ProjectFactory, theme: str) -> None:
    page = _html(make_project, theme)

    buttons = page.select('[data-maatlog-component="back-to-top"]')

    assert len(buttons) == 1


@pytest.mark.parametrize("theme", ["maatlog-base", "maatlog-default"])
def test_button_starts_hidden_and_is_labelled(make_project: ProjectFactory, theme: str) -> None:
    button = _html(make_project, theme).select_one(".maatlog-back-to-top")

    assert button is not None
    assert button.get("type") == "button"
    # JavaScript 無効時に出てはならないので、初期状態は hidden。
    assert "hidden" in button
    assert button.get("aria-label")


@pytest.mark.parametrize("theme", ["maatlog-base", "maatlog-default"])
def test_button_icon_is_hidden_from_assistive_technology(make_project: ProjectFactory, theme: str) -> None:
    icon = _html(make_project, theme).select_one(".maatlog-back-to-top .maatlog-back-to-top-icon")

    assert icon is not None
    assert icon.get("aria-hidden") == "true"
    assert icon.get("focusable") == "false"


@pytest.mark.parametrize("theme", ["maatlog-base", "maatlog-default"])
def test_button_sits_outside_the_layout_element(make_project: ProjectFactory, theme: str) -> None:
    # position: fixed が祖先の containing block 化に巻き込まれないよう、
    # レイアウト要素の外側に出す。
    page = _html(make_project, theme)

    assert page.select_one('[data-maatlog-component="layout"] .maatlog-back-to-top') is None
