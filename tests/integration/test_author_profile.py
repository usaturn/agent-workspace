"""Integration coverage for author profile pages."""

from __future__ import annotations

import pytest
from conftest import ProjectFactory

from maatlog.errors import MaatlogBuildError

POST_ONE = """---
maatlog-post: true
maatlog-slug: one
maatlog-published-at: 2026-07-31T09:00:00Z
maatlog-authors: [alice]
---
# One

First post.
"""

POST_TWO = """---
maatlog-post: true
maatlog-slug: two
maatlog-published-at: 2026-07-30T09:00:00Z
maatlog-authors: [bob]
---
# Two

Second post.
"""

BASE_FILES = {"one.md": POST_ONE, "two.md": POST_TWO}

AUTHORS = {"alice": "Alice Anderson", "bob": "Bob"}


def codes_of(error: MaatlogBuildError) -> list[str]:
    return [item.code for item in error.diagnostics]


@pytest.mark.parametrize(
    ("profile", "expected_code"),
    [
        ({"role": "Editor"}, None),
        ({"featured_posts": ["nope"]}, "maatlog.author.featured-unknown"),
        ({"featured_posts": ["two"]}, "maatlog.author.featured-foreign"),
        ({"about_docname": "authors/missing"}, "maatlog.author.about-unknown"),
        ({"avatar": "authors/absent.png"}, "maatlog.image.missing"),
    ],
)
def test_profile_cross_references_are_validated_during_build(
    make_project: ProjectFactory, profile: dict[str, object], expected_code: str | None
) -> None:
    site = make_project(
        files=BASE_FILES,
        config={"maatlog_authors": AUTHORS, "maatlog_author_profiles": {"alice": profile}},
    )

    if expected_code is None:
        site.build()
        return

    with pytest.raises(MaatlogBuildError) as excinfo:
        site.build()
    assert codes_of(excinfo.value) == [expected_code]


def test_profile_for_an_author_absent_from_maatlog_authors_fails(make_project: ProjectFactory) -> None:
    site = make_project(
        files=BASE_FILES,
        config={"maatlog_authors": AUTHORS, "maatlog_author_profiles": {"carol": {"role": "Ghost"}}},
    )

    with pytest.raises(MaatlogBuildError) as excinfo:
        site.build()

    assert codes_of(excinfo.value) == ["maatlog.author.profile-unknown"]
