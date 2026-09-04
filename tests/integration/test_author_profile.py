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


PNG_1X1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000a49444154789c6360000002000100fdff03fa0000000049454e44ae426082"
)


def test_avatar_is_copied_into_the_image_directory(make_project: ProjectFactory) -> None:
    site = make_project(
        files={**BASE_FILES, "authors/alice.png": PNG_1X1},
        config={
            "maatlog_authors": AUTHORS,
            "maatlog_author_profiles": {"alice": {"avatar": "authors/alice.png"}},
        },
    )

    result = site.build()

    copied = sorted(path.name for path in result.path("_images").iterdir())
    assert "alice.png" in copied


INDEX_WITHOUT_ABOUT = """Root
====

.. toctree::

   one
   two
"""

ABOUT_ALICE = """# About Alice

Alice writes about Python.
"""


ABOUT_PROFILE_CONFIG = {
    "maatlog_authors": AUTHORS,
    "maatlog_author_profiles": {"alice": {"about_docname": "authors/alice"}},
}
ABOUT_FILES = {**BASE_FILES, "index.rst": INDEX_WITHOUT_ABOUT, "authors/alice.md": ABOUT_ALICE}


def test_about_document_outside_the_toctree_does_not_warn(make_project: ProjectFactory) -> None:
    result = make_project(files=ABOUT_FILES, config=ABOUT_PROFILE_CONFIG).build()

    assert "toc.not_included" not in result.warnings
    assert result.app.env.metadata["authors/alice"].get("orphan") is True


def test_a_document_outside_the_toctree_still_warns_without_a_profile(
    make_project: ProjectFactory,
) -> None:
    """orphan 抑止は About 文書だけに効く。無関係な文書の警告は消さない。"""
    result = make_project(
        files=ABOUT_FILES,
        config={"maatlog_authors": AUTHORS},
    ).build()

    assert "toc.not_included" in result.warnings
