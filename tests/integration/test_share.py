"""Issue #64: Share ボタンのマークアップ契約と HTML 出力。"""

from __future__ import annotations

import pytest
from conftest import HtmlPage, ProjectFactory

POST_PROJECT = {
    "post.md": """---
maatlog-post: true
maatlog-slug: share-me
maatlog-published-at: 2026-08-01T09:00:00Z
---
# Share Me

A shareable blog post body.
""",
}

OTHER_PROJECT = {
    "about.rst": "About\n=====\n\nA plain page.\n",
}


def _post_html(make_project: ProjectFactory, theme: str) -> HtmlPage:
    return make_project(files=POST_PROJECT, theme=theme).build().html("post.html")


@pytest.mark.parametrize("theme", ["maatlog-base", "maatlog-default"])
def test_post_page_renders_exactly_one_share_control(make_project: ProjectFactory, theme: str) -> None:
    page = _post_html(make_project, theme)

    assert len(page.select('[data-maatlog-component="share"]')) == 1

    button = page.select_one(".maatlog-share-button")
    assert button is not None
    assert button.get("type") == "button"
    assert button.get("aria-label")

    status = page.select_one(".maatlog-share-status")
    assert status is not None
    assert status.get("role") == "status" or status.get("aria-live") in ("polite", "assertive")


@pytest.mark.parametrize("theme", ["maatlog-base", "maatlog-default"])
def test_share_control_is_absent_on_non_post_pages(make_project: ProjectFactory, theme: str) -> None:
    page = make_project(files=OTHER_PROJECT, theme=theme).build().html("about.html")

    assert page.select_one('[data-maatlog-component="share"]') is None


@pytest.mark.parametrize("theme", ["maatlog-base", "maatlog-default"])
def test_post_page_emits_a_canonical_link(make_project: ProjectFactory, theme: str) -> None:
    page = _post_html(make_project, theme)

    canonical = page.select_one('link[rel="canonical"]')
    assert canonical is not None
    assert canonical.get("href")
