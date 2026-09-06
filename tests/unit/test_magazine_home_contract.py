from __future__ import annotations

from collections.abc import Sequence

import pytest

from maatlog.views import FEATURED_LIMIT, PostCardView, project_featured_latest


def _card(slug: str) -> PostCardView:
    return PostCardView(
        title=slug,
        page_url=f"{slug}.html",
        published_at=None,
        excerpt=None,
        image_url=None,
        tags=(),
        categories=(),
        authors=(),
        external_url=None,
        slug=slug,
    )


def _slugs(cards: Sequence[PostCardView]) -> tuple[str | None, ...]:
    return tuple(card.slug for card in cards)


def test_featured_limit_is_three() -> None:
    assert FEATURED_LIMIT == 3


def test_project_splits_default_featured_and_unlimited_latest() -> None:
    eligible = tuple(_card(f"p{i}") for i in range(5))
    featured, latest = project_featured_latest(eligible)
    assert _slugs(featured) == ("p0", "p1", "p2")
    assert _slugs(latest) == ("p3", "p4")


def test_project_truncates_latest_when_limit_is_set() -> None:
    eligible = tuple(_card(f"p{i}") for i in range(5))
    featured, latest = project_featured_latest(eligible, latest_limit=1)
    assert _slugs(featured) == ("p0", "p1", "p2")
    assert _slugs(latest) == ("p3",)


@pytest.mark.parametrize(
    ("count", "featured_slugs", "latest_slugs"),
    [
        (0, (), ()),
        (1, ("p0",), ()),
        (2, ("p0", "p1"), ()),
        (3, ("p0", "p1", "p2"), ()),
        (4, ("p0", "p1", "p2"), ("p3",)),
    ],
)
def test_project_uses_available_cards_below_the_featured_limit(
    count: int,
    featured_slugs: tuple[str, ...],
    latest_slugs: tuple[str, ...],
) -> None:
    eligible = tuple(_card(f"p{i}") for i in range(count))
    featured, latest = project_featured_latest(eligible, latest_limit=10)
    assert _slugs(featured) == featured_slugs
    assert _slugs(latest) == latest_slugs


def test_project_keeps_unselected_configured_cards_in_latest() -> None:
    eligible = tuple(_card(slug) for slug in ("lead", "a", "b", "kept", "tail"))
    featured, latest = project_featured_latest(
        eligible,
        featured=(_card("lead"), _card("a"), _card("b")),
        latest_limit=2,
    )
    assert _slugs(featured) == ("lead", "a", "b")
    assert _slugs(latest) == ("kept", "tail")


def test_project_does_not_drop_fourth_specified_from_latest() -> None:
    eligible = tuple(_card(slug) for slug in ("a", "b", "c", "d", "e"))
    specified = tuple(_card(slug) for slug in ("d", "a", "b", "c"))
    featured, latest = project_featured_latest(
        eligible,
        featured=specified[:FEATURED_LIMIT],
        latest_limit=10,
    )
    assert _slugs(featured) == ("d", "a", "b")
    assert "c" in _slugs(latest)
