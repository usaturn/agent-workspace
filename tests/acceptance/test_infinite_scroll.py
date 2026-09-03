"""Issue #63 の受け入れ条件を実ブラウザで検証する。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from acceptance.server import serve_directory
from playwright.sync_api import Page, sync_playwright

if TYPE_CHECKING:
    from acceptance.site import AcceptanceBuildResult, AcceptanceSite

ARCHIVE_PAGE = "blog.html"
SECOND_PAGE = "blog/page/2.html"

# 4 本足して公開記事を 6 本にする。page_size=1 なので blog.html + page/2..6 の 6 ページ。
EXTRA_POSTS: dict[str, str] = {
    f"posts/scroll-{number}.rst": (
        ":maatlog-post: true\n"
        f":maatlog-slug: scroll-{number}\n"
        f":maatlog-published-at: 2026-08-0{number}T12:00:00Z\n"
        "\n"
        f"Scroll post {number}\n"
        "===================\n"
        "\n"
        f"Filler body {number}.\n"
    )
    for number in (1, 2, 3, 4)
}

# 追加記事は toctree に載らない。ページ生成には影響しないので警告だけ黙らせる。
ARCHIVE_CONFIG: dict[str, object] = {
    "maatlog_page_size": 1,
    "suppress_warnings": ["toc.not_included"],
}


def build_paginated_site(site: AcceptanceSite) -> AcceptanceBuildResult:
    """6 ページのアーカイブを持つ受け入れサイトをビルドする。"""
    return site.build(
        "html",
        theme="maatlog-default",
        config_overrides=ARCHIVE_CONFIG,
        extra_files=EXTRA_POSTS,
    )


def open_archive(page: Page, base_url: str) -> None:
    """アーカイブ 1 ページ目を開き、runtime の初期化完了まで待つ。"""
    page.goto(f"{base_url}{ARCHIVE_PAGE}", wait_until="load")
    page.wait_for_selector(".maatlog-infinite-sentinel", state="attached")


def slugs(page: Page) -> list[str]:
    """一覧に並んでいるカードの data-slug を文書順で返す。"""
    return page.evaluate(
        "() => [...document.querySelectorAll('.maatlog-post-card')].map((card) => card.dataset.slug)"
    )


def scroll_to_bottom(page: Page) -> None:
    page.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")


@pytest.mark.browser
def test_the_next_page_is_appended_near_the_end_of_the_list(site: AcceptanceSite) -> None:
    result = build_paginated_site(site)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_context().new_page()
            with serve_directory(result.outdir) as base_url:
                open_archive(page, base_url)
                before = slugs(page)
                assert len(before) == 1

                scroll_to_bottom(page)
                page.wait_for_function("() => document.querySelectorAll('.maatlog-post-card').length > 1")

                after = slugs(page)

            assert len(after) > len(before)
            assert after[: len(before)] == before
            # 追加は既存の単一グリッドの中。ページごとに grid を生やさない。
            assert page.evaluate("() => document.querySelectorAll('.maatlog-post-grid').length") == 1
        finally:
            browser.close()


@pytest.mark.browser
def test_cards_are_never_appended_twice(site: AcceptanceSite) -> None:
    result = build_paginated_site(site)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_context().new_page()
            with serve_directory(result.outdir) as base_url:
                open_archive(page, base_url)
                for _ in range(8):
                    scroll_to_bottom(page)
                    page.wait_for_timeout(150)
                loaded = slugs(page)

            assert loaded == sorted(set(loaded), key=loaded.index)
            assert len(loaded) == len(set(loaded))
        finally:
            browser.close()


@pytest.mark.browser
def test_loading_stops_on_the_last_page(site: AcceptanceSite) -> None:
    result = build_paginated_site(site)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_context().new_page()
            with serve_directory(result.outdir) as base_url:
                open_archive(page, base_url)
                for _ in range(10):
                    scroll_to_bottom(page)
                    page.wait_for_timeout(150)

                # 6 ページぶんすべてが 1 枚の一覧に並び、sentinel は役目を終えて消える。
                assert len(slugs(page)) == 6
                page.wait_for_selector(".maatlog-infinite-sentinel", state="detached")
                assert page.query_selector(".maatlog-pagination") is not None
        finally:
            browser.close()
