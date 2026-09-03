"""Issue #60 アーカイブ絞り込みの受け入れ条件を実ブラウザで検証する。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from acceptance.server import serve_directory
from playwright.sync_api import Page, sync_playwright

if TYPE_CHECKING:
    from acceptance.site import AcceptanceSite

ARCHIVE_PAGE = "blog.html"

# SOURCE_DATE_EPOCH (2026-08-15) 以前の投稿のみ公開される。
FIXTURE_POSTS: dict[str, str] = {
    "posts/sphinx-only.rst": (
        ":maatlog-post: true\n"
        ":maatlog-slug: sphinx-only\n"
        ":maatlog-published-at: 2026-08-01T00:00:00Z\n"
        ":maatlog-tags: sphinx\n"
        ":maatlog-categories: engineering\n"
        ":maatlog-authors: alice\n"
        "\n"
        "Sphinx Only\n"
        "===========\n"
        "\n"
        "Body.\n"
    ),
    "posts/python-ops.rst": (
        ":maatlog-post: true\n"
        ":maatlog-slug: python-ops\n"
        ":maatlog-published-at: 2026-08-02T00:00:00Z\n"
        ":maatlog-tags: python\n"
        ":maatlog-categories: ops\n"
        ":maatlog-authors: bob\n"
        "\n"
        "Python Ops\n"
        "==========\n"
        "\n"
        "Body.\n"
    ),
    "posts/both-tags.rst": (
        ":maatlog-post: true\n"
        ":maatlog-slug: both-tags\n"
        ":maatlog-published-at: 2026-08-03T00:00:00Z\n"
        ":maatlog-tags: sphinx, python\n"
        ":maatlog-categories: engineering\n"
        ":maatlog-authors: alice\n"
        "\n"
        "Both Tags\n"
        "=========\n"
        "\n"
        "Body.\n"
    ),
}

EXTRA_CONFIG = {
    "maatlog_tags": {"sphinx": "Sphinx", "python": "Python", "data-analysis": "データ 分析"},
}


def _card_hidden(page: Page, slug: str) -> bool:
    return page.evaluate(
        """(slug) => {
            const card = document.querySelector(`.maatlog-post-card[data-slug="${slug}"]`);
            return card === null ? true : card.hidden;
        }""",
        slug,
    )


@pytest.mark.browser
def test_filter_by_tag_category_author_and_clear(site: AcceptanceSite) -> None:
    result = site.build(
        "html",
        theme="maatlog-default",
        extra_files=FIXTURE_POSTS,
        config_overrides=EXTRA_CONFIG,
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page()
            with serve_directory(result.outdir) as base_url:
                page.goto(f"{base_url}{ARCHIVE_PAGE}", wait_until="load")
                page.wait_for_timeout(200)

                assert page.locator('[data-maatlog-component="archive-filter"]').count() == 1
                assert not _card_hidden(page, "sphinx-only")
                assert not _card_hidden(page, "python-ops")
                assert not _card_hidden(page, "both-tags")

                page.click('[data-maatlog-filter-axis="tag"] [data-maatlog-filter-value="sphinx"]')
                assert not _card_hidden(page, "sphinx-only")
                assert not _card_hidden(page, "both-tags")
                assert _card_hidden(page, "python-ops")

                page.click('[data-maatlog-filter-axis="category"] [data-maatlog-filter-value="engineering"]')
                assert not _card_hidden(page, "sphinx-only")
                assert not _card_hidden(page, "both-tags")
                assert _card_hidden(page, "python-ops")

                page.click('[data-maatlog-filter-axis="author"] [data-maatlog-filter-value="bob"]')
                # Tag=sphinx AND Category=engineering AND Author=bob → fixture cards all hidden
                assert _card_hidden(page, "sphinx-only")
                assert _card_hidden(page, "both-tags")
                assert _card_hidden(page, "python-ops")
                assert page.locator(".maatlog-archive-empty-filtered:not([hidden])").count() == 1
                assert "No matching posts." in page.locator(".maatlog-archive-empty-filtered").inner_text()

                page.click("[data-maatlog-filter-reset]")
                assert not _card_hidden(page, "sphinx-only")
                assert not _card_hidden(page, "python-ops")
                assert not _card_hidden(page, "both-tags")
                assert page.locator(".maatlog-archive-empty-filtered[hidden]").count() == 1
        finally:
            browser.close()


@pytest.mark.browser
def test_same_axis_or_and_japanese_label(site: AcceptanceSite) -> None:
    japanese_post = {
        "posts/data-post.rst": (
            ":maatlog-post: true\n"
            ":maatlog-slug: data-post\n"
            ":maatlog-published-at: 2026-08-04T00:00:00Z\n"
            ":maatlog-tags: data-analysis\n"
            ":maatlog-categories: engineering\n"
            ":maatlog-authors: alice\n"
            "\n"
            "Data Post\n"
            "=========\n"
            "\n"
            "Body.\n"
        ),
    }
    result = site.build(
        "html",
        theme="maatlog-default",
        extra_files={**FIXTURE_POSTS, **japanese_post},
        config_overrides=EXTRA_CONFIG,
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page()
            with serve_directory(result.outdir) as base_url:
                page.goto(f"{base_url}{ARCHIVE_PAGE}", wait_until="load")
                page.wait_for_timeout(200)

                chip = page.locator('[data-maatlog-filter-value="data-analysis"]')
                assert chip.inner_text() == "データ 分析"
                chip.click()
                assert not _card_hidden(page, "data-post")
                assert _card_hidden(page, "sphinx-only")
                assert _card_hidden(page, "python-ops")
                assert _card_hidden(page, "both-tags")

                # Same-axis OR: add sphinx → data-post + sphinx-tagged fixture cards
                page.click('[data-maatlog-filter-axis="tag"] [data-maatlog-filter-value="sphinx"]')
                assert not _card_hidden(page, "data-post")
                assert not _card_hidden(page, "sphinx-only")
                assert not _card_hidden(page, "both-tags")
                assert _card_hidden(page, "python-ops")
        finally:
            browser.close()


@pytest.mark.browser
def test_content_added_reapplies_active_filter(site: AcceptanceSite) -> None:
    result = site.build(
        "html",
        theme="maatlog-default",
        extra_files=FIXTURE_POSTS,
        config_overrides=EXTRA_CONFIG,
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page()
            with serve_directory(result.outdir) as base_url:
                page.goto(f"{base_url}{ARCHIVE_PAGE}", wait_until="load")
                page.wait_for_timeout(200)

                page.click('[data-maatlog-filter-axis="tag"] [data-maatlog-filter-value="sphinx"]')
                page.evaluate(
                    """() => {
                      const archive = document.querySelector('[data-maatlog-component="archive"]');
                      const list = document.querySelector('.maatlog-post-list .maatlog-post-grid')
                        || document.querySelector('.maatlog-post-list');
                      const card = document.createElement('article');
                      card.className = 'maatlog-post-card';
                      card.setAttribute('data-slug', 'appended-other');
                      card.setAttribute('data-maatlog-tags', '["other"]');
                      card.setAttribute('data-maatlog-categories', '[]');
                      card.setAttribute('data-maatlog-authors', '[]');
                      card.innerHTML = '<h2 class="maatlog-post-card-title">Appended</h2>';
                      list.appendChild(card);
                      archive.dispatchEvent(new CustomEvent('maatlog:content-added', {
                        bubbles: true,
                        detail: { cards: [card], url: window.location.href },
                      }));
                    }"""
                )
                assert _card_hidden(page, "appended-other")
                assert not _card_hidden(page, "sphinx-only")
        finally:
            browser.close()
