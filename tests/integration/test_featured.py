"""Integration tests for configured featured post selection (maatlog_featured_posts)."""

from __future__ import annotations

from conftest import ProjectFactory


def test_home_uses_configured_featured_order(make_project: ProjectFactory) -> None:
    files = {
        "index.rst": "Home\n====\n",
        **{
            f"{slug}.md": f"""---
maatlog-post: true
maatlog-slug: {slug}
maatlog-published-at: 2026-07-0{n}T09:00:00Z
---
# {slug}
"""
            for n, slug in enumerate(("oldest", "mid", "newer", "new", "newest"), start=1)
        },
    }
    result = make_project(
        files=files,
        config={"maatlog_home_docname": "index", "maatlog_featured_posts": ["oldest", "newest"]},
    ).build()
    home = result.html("index.html")
    featured = [card.get("data-slug") for card in home.select(".maatlog-post-featured .maatlog-post-card")]
    assert featured[:2] == ["oldest", "newest"]
    assert "oldest" not in [card.get("data-slug") for card in home.select(".maatlog-post-grid .maatlog-post-card")]
