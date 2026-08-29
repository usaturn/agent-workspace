"""The stylesheets that ship with the official themes."""

from __future__ import annotations

import pytest
from conftest import ProjectFactory

LAYOUT_PROJECT = {
    "about.rst": "About\n=====\n\nA plain page.\n",
}

NEW_CUSTOM_PROPERTIES = (
    "--maatlog-nav-width",
    "--maatlog-toc-width",
    "--maatlog-banner-background",
    "--maatlog-banner-height",
)


def _stylesheet(make_project: ProjectFactory, theme: str) -> str:
    result = make_project(files=LAYOUT_PROJECT, theme=theme).build()
    return result.asset("_static/maatlog.css").read_text(encoding="utf-8")


@pytest.mark.parametrize("theme", ["maatlog-base", "maatlog-default"])
@pytest.mark.parametrize("prop", NEW_CUSTOM_PROPERTIES)
def test_new_custom_properties_are_declared(make_project: ProjectFactory, theme: str, prop: str) -> None:
    assert prop in _stylesheet(make_project, theme)


def test_base_neutralises_the_basic_theme_float(make_project: ProjectFactory) -> None:
    css = _stylesheet(make_project, "maatlog-base")

    assert ".maatlog-layout" in css
    assert ".maatlog-layout-main .documentwrapper" in css
    assert "float: none" in css


def test_base_styles_the_skip_link(make_project: ProjectFactory) -> None:
    css = _stylesheet(make_project, "maatlog-base")

    assert ".maatlog-skip-link" in css
