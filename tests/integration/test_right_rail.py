"""The right rail's author summary across every page kind."""

from __future__ import annotations

from typing import Any

import pytest
from conftest import ProjectFactory

from maatlog.extension import inject_maatlog_page_context

RAIL_PROJECT = {
    "post.md": """---
maatlog-post: true
maatlog-slug: hello
maatlog-published-at: 2026-07-31T09:00:00Z
maatlog-authors: [bob, alice]
---
# Hello

## Section A

Body.
""",
    "about.rst": "About\n=====\n\nA plain page that is not a post.\n",
}

RAIL_CONFIG: dict[str, object] = {
    "maatlog_authors": {"alice": "Alice Anderson", "bob": "Bob Brown"},
    "maatlog_author_profiles": {
        "alice": {"bio_short": "Python developer.", "links": [{"type": "github", "url": "https://github.com/x"}]}
    },
    "maatlog_default_author": "alice",
    "maatlog_archive_docname": "blog",
}


def _context_for(make_project: ProjectFactory, pagename: str, **overrides: object) -> dict[str, Any]:
    config = {**RAIL_CONFIG, **overrides}
    result = make_project(files=RAIL_PROJECT, theme="maatlog-default", config=config).build()
    context: dict[str, Any] = {}
    inject_maatlog_page_context(result.app, pagename, "page.html", context, None)
    return context


def test_post_page_summarises_the_posts_own_authors_in_order(make_project: ProjectFactory) -> None:
    summaries = _context_for(make_project, "post")["maatlog"]["author_summaries"]

    assert [item["slug"] for item in summaries] == ["bob", "alice"]
    assert summaries[0]["display_name"] == "Bob Brown"


def test_normal_page_summarises_the_default_author(make_project: ProjectFactory) -> None:
    summaries = _context_for(make_project, "about")["maatlog"]["author_summaries"]

    assert [item["slug"] for item in summaries] == ["alice"]
    assert summaries[0]["bio_short"] == "Python developer."
    assert summaries[0]["profile_url"].endswith("blog/author/alice.html")


def test_no_summary_without_a_default_author(make_project: ProjectFactory) -> None:
    summaries = _context_for(make_project, "about", maatlog_default_author=None)["maatlog"]["author_summaries"]

    assert summaries == ()


def test_the_first_configured_author_is_never_chosen_implicitly(make_project: ProjectFactory) -> None:
    # maatlog_authors の先頭は alice だが、既定著者を設定しなければ誰も選ばれない。
    summaries = _context_for(make_project, "about", maatlog_default_author=None)["maatlog"]["author_summaries"]

    assert summaries == ()


def test_a_post_without_authors_falls_back_to_the_default_author(make_project: ProjectFactory) -> None:
    files = {
        **RAIL_PROJECT,
        "post.md": RAIL_PROJECT["post.md"].replace("maatlog-authors: [bob, alice]\n", ""),
    }
    result = make_project(files=files, theme="maatlog-default", config=RAIL_CONFIG).build()
    context: dict[str, Any] = {}
    inject_maatlog_page_context(result.app, "post", "page.html", context, None)

    assert [item["slug"] for item in context["maatlog"]["author_summaries"]] == ["alice"]


def test_an_unknown_default_author_fails_the_build(make_project: ProjectFactory) -> None:
    from maatlog.errors import MaatlogBuildError

    site = make_project(
        files=RAIL_PROJECT, theme="maatlog-default", config={**RAIL_CONFIG, "maatlog_default_author": "carol"}
    )

    with pytest.raises(MaatlogBuildError) as excinfo:
        site.build()

    assert [item.code for item in excinfo.value.diagnostics] == ["maatlog.config.invalid"]


PAGED_PROJECT = {
    "one.md": """---
maatlog-post: true
maatlog-slug: one
maatlog-published-at: 2026-07-31T09:00:00Z
maatlog-authors: [bob]
---
# One

Body.
""",
    "two.md": """---
maatlog-post: true
maatlog-slug: two
maatlog-published-at: 2026-07-30T09:00:00Z
maatlog-authors: [bob]
---
# Two

Body.
""",
}


def test_author_archive_page_two_summarises_that_author_not_the_default(
    make_project: ProjectFactory,
) -> None:
    from maatlog.extension import collect_archive_pages

    result = make_project(
        files=PAGED_PROJECT,
        theme="maatlog-default",
        config={**RAIL_CONFIG, "maatlog_page_size": 1},
    ).build()
    contexts = {name: context for name, context, _ in collect_archive_pages(result.app)}

    summaries = contexts["blog/author/bob/page/2"]["maatlog"]["author_summaries"]
    assert [item["slug"] for item in summaries] == ["bob"]


def test_profile_page_has_no_author_summary(make_project: ProjectFactory) -> None:
    from maatlog.extension import collect_archive_pages

    result = make_project(
        files=PAGED_PROJECT,
        theme="maatlog-default",
        config={**RAIL_CONFIG, "maatlog_author_profiles": {"bob": {"bio_short": "Writer."}}},
    ).build()
    contexts = {name: context for name, context, _ in collect_archive_pages(result.app)}

    assert contexts["blog/author/bob"]["maatlog"]["page_kind"] == "profile"
    assert contexts["blog/author/bob"]["maatlog"]["author_summaries"] == ()


def test_tag_archive_summarises_the_default_author(make_project: ProjectFactory) -> None:
    from maatlog.extension import collect_archive_pages

    result = make_project(files=RAIL_PROJECT, theme="maatlog-default", config=RAIL_CONFIG).build()
    contexts = {name: context for name, context, _ in collect_archive_pages(result.app)}

    assert [item["slug"] for item in contexts["blog"]["maatlog"]["author_summaries"]] == ["alice"]
