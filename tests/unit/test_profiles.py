"""Unit coverage for author profile statistics, initials, and cross-references."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from maatlog.model import Post, PublicationStatus
from maatlog.profiles import author_initials, author_stats

TOKYO = ZoneInfo("Asia/Tokyo")


def make_post(slug: str, *, authors: tuple[str, ...], published_at: datetime) -> Post:
    return Post(
        docname=slug,
        source_path=f"{slug}.md",
        title=slug.title(),
        slug=slug,
        published_at=published_at,
        expires_at=None,
        tags=(),
        categories=(),
        authors=authors,
        excerpt=None,
        image_uri=None,
        canonical_url=None,
        external_url=None,
        status=PublicationStatus.PUBLISHED,
    )


PUBLISHED = (
    make_post("newest", authors=("alice",), published_at=datetime(2026, 9, 1, 9, 0, tzinfo=UTC)),
    make_post("middle", authors=("alice", "bob"), published_at=datetime(2025, 5, 1, 9, 0, tzinfo=UTC)),
    make_post("oldest", authors=("bob",), published_at=datetime(2024, 1, 1, 9, 0, tzinfo=UTC)),
)


@pytest.mark.parametrize(
    ("display_name", "expected"),
    [
        ("Alice Anderson", "AA"),
        ("alice anderson", "AA"),
        ("Alice", "A"),
        ("Alice B. Anderson", "AB"),
        ("   ", ""),
        ("", ""),
    ],
)
def test_author_initials(display_name: str, expected: str) -> None:
    assert author_initials(display_name) == expected


def test_author_stats_counts_only_that_author() -> None:
    stats = author_stats(PUBLISHED, "alice", timezone=UTC)

    assert stats.post_count == 2
    assert stats.writing_since == 2025
    assert stats.latest_post == datetime(2026, 9, 1, 9, 0, tzinfo=UTC)


def test_author_stats_uses_configured_timezone_for_writing_since() -> None:
    """2024-12-31T20:00Z は Asia/Tokyo では 2025-01-01。"""
    posts = (make_post("edge", authors=("alice",), published_at=datetime(2024, 12, 31, 20, 0, tzinfo=UTC)),)

    assert author_stats(posts, "alice", timezone=TOKYO).writing_since == 2025
    assert author_stats(posts, "alice", timezone=UTC).writing_since == 2024


def test_author_stats_is_empty_for_an_author_without_published_posts() -> None:
    stats = author_stats(PUBLISHED, "carol", timezone=UTC)

    assert stats.post_count == 0
    assert stats.writing_since is None
    assert stats.latest_post is None
