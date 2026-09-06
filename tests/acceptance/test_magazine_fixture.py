"""Magazine 専用 fixture がビルドでき、既存コーパスと分離されていることを確認する."""

from __future__ import annotations

from typing import TYPE_CHECKING

from acceptance.magazine import HOME_PAGE, PAGE_SIZE, PUBLISHED_SLUGS, UNPUBLISHED_SLUGS

if TYPE_CHECKING:
    from acceptance.site import AcceptanceSite


def test_magazine_fixture_builds_a_dedicated_home(magazine_site: AcceptanceSite) -> None:
    result = magazine_site.build("html", theme="maatlog-default")

    assert result.succeeded
    assert result.exists("home.html")
    assert result.exists("blog.html")
    assert result.exists("index.html")


def test_magazine_fixture_publishes_exactly_the_expected_corpus(magazine_site: AcceptanceSite) -> None:
    result = magazine_site.build("html", theme="maatlog-default")
    index = result.domain().data["index"]
    assert index is not None
    published = tuple(post.slug for post in index.published)

    assert published == PUBLISHED_SLUGS
    for slug in UNPUBLISHED_SLUGS:
        assert slug not in published


def test_magazine_home_shows_featured_and_latest_without_duplication(magazine_site: AcceptanceSite) -> None:
    result = magazine_site.build("html", theme="maatlog-default")
    home = result.html(HOME_PAGE)
    slugs = [card["data-slug"] for card in home.select(".maatlog-post-card")]

    # Featured 3 + Latest 9 = 公開 12 本ちょうど。重複しない。
    assert len(slugs) == 3 + PAGE_SIZE
    assert len(set(slugs)) == len(slugs)
    assert set(slugs) == set(PUBLISHED_SLUGS)
