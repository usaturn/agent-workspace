"""Integration tests for MaatLog archive HTML pages (html / dirhtml)."""

from __future__ import annotations

import pytest
from conftest import ProjectFactory

# SOURCE_DATE_EPOCH default in fixtures is 2026-08-01T00:00:00Z — publish before that.
MULTIPAGE_PROJECT = {
    "one.md": """---
maatlog-post: true
maatlog-slug: one
maatlog-published-at: 2026-07-31T09:00:00Z
maatlog-tags: [sphinx]
maatlog-categories: [engineering]
maatlog-authors: [alice]
---
# One

First sphinx post.
""",
    "two.md": """---
maatlog-post: true
maatlog-slug: two
maatlog-published-at: 2026-07-30T09:00:00Z
maatlog-tags: [sphinx]
maatlog-categories: [engineering]
maatlog-authors: [alice]
---
# Two

Second sphinx post.
""",
    "three.md": """---
maatlog-post: true
maatlog-slug: three
maatlog-published-at: 2026-07-29T09:00:00Z
maatlog-tags: [python]
maatlog-authors: [bob]
---
# Three

Non-sphinx post for pagination contrast.
""",
}


@pytest.mark.parametrize(
    ("builder", "expected"),
    [
        ("html", "blog/tag/sphinx.html"),
        ("dirhtml", "blog/tag/sphinx/index.html"),
    ],
)
def test_archive_uses_builder_uri(make_project: ProjectFactory, builder: str, expected: str) -> None:
    result = make_project(
        files=MULTIPAGE_PROJECT,
        builder=builder,
        config={"maatlog_page_size": 1},
    ).build()
    assert result.path(expected).exists()
    assert result.html(expected).select_one(".maatlog-pagination")


@pytest.mark.parametrize(
    ("builder", "all_posts_path", "page_two_path"),
    [
        ("html", "blog.html", "blog/page/2.html"),
        ("dirhtml", "blog/index.html", "blog/page/2/index.html"),
    ],
)
def test_all_posts_archive_paginates(
    make_project: ProjectFactory,
    builder: str,
    all_posts_path: str,
    page_two_path: str,
) -> None:
    result = make_project(
        files=MULTIPAGE_PROJECT,
        builder=builder,
        config={"maatlog_page_size": 2},
    ).build()
    assert result.path(all_posts_path).exists()
    assert result.path(page_two_path).exists()
    page = result.html(all_posts_path)
    assert page.select_one(".maatlog-archive[data-maatlog-component='archive']")
    assert page.select_one(".maatlog-pagination")
    assert page.select_one(".maatlog-post-card")


def test_empty_all_posts_archive_is_generated(make_project: ProjectFactory) -> None:
    result = make_project(files={"notes.rst": "Notes\n=====\n\nNo posts here.\n"}).build()
    assert result.path("blog.html").exists()
    page = result.html("blog.html")
    assert page.select_one(".maatlog-archive")
    assert "No posts." in page.text
    assert page.select_one(".maatlog-pagination")
