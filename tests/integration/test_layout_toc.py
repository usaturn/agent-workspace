"""Integration tests for the right-hand table of contents sidebar."""

from __future__ import annotations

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

## Section B

Second section body.
""",
    "about.rst": "About\n=====\n\nA plain page with a single heading.\n",
}


def test_post_cards_carry_anchor_ids(make_project: ProjectFactory) -> None:
    result = make_project(files=LAYOUT_PROJECT, theme="maatlog-default").build()
    page = result.html("blog.html")

    card = page.select_one(".maatlog-post-card[data-slug='hello']")
    assert card is not None
    assert card["id"] == "maatlog-post-hello"
