"""Integration tests for the header banner and the left navigation sidebar."""

from __future__ import annotations

import pytest
from conftest import ProjectFactory

LAYOUT_PROJECT = {
    "post.md": """---
maatlog-post: true
maatlog-slug: hello
maatlog-published-at: 2026-07-31T09:00:00Z
maatlog-tags: [sphinx]
maatlog-categories: [engineering]
maatlog-authors: [alice]
---
# Hello

## Section A

First section body.
""",
    "about.rst": "About\n=====\n\nA plain page that is not a post.\n",
}

BANNER_PAGES = ("index.html", "about.html", "post.html", "blog.html")


@pytest.mark.parametrize("page_name", BANNER_PAGES)
def test_banner_is_on_every_page(make_project: ProjectFactory, page_name: str) -> None:
    result = make_project(files=LAYOUT_PROJECT, theme="maatlog-default").build()
    page = result.html(page_name)

    assert page.select_one(".maatlog-banner[data-maatlog-component='banner']")
    assert page.select_one(".maatlog-banner .maatlog-banner-title")
    assert page.select_one(".maatlog-banner .maatlog-banner-search")


def test_banner_shows_the_tagline_when_configured(make_project: ProjectFactory) -> None:
    result = make_project(
        files=LAYOUT_PROJECT,
        theme="maatlog-default",
        config={"maatlog_tagline": "Notes on Sphinx"},
    ).build()
    page = result.html("about.html")

    assert page.select_one(".maatlog-banner-tagline")
    assert "Notes on Sphinx" in page


def test_banner_omits_the_tagline_when_unset(make_project: ProjectFactory) -> None:
    result = make_project(files=LAYOUT_PROJECT, theme="maatlog-default").build()
    page = result.html("about.html")

    assert page.select_one(".maatlog-banner-tagline") is None


def test_banner_omits_the_logo_when_html_logo_is_unset(make_project: ProjectFactory) -> None:
    result = make_project(files=LAYOUT_PROJECT, theme="maatlog-default").build()
    page = result.html("about.html")

    assert page.select_one(".maatlog-banner-logo") is None
    assert page.select_one(".maatlog-banner-title")


def test_banner_title_links_to_the_root_document(make_project: ProjectFactory) -> None:
    result = make_project(files=LAYOUT_PROJECT, theme="maatlog-default").build()
    page = result.html("about.html")

    link = page.select_one(".maatlog-banner-title a")
    assert link is not None
    assert link["href"] in {"index.html", "#"}
