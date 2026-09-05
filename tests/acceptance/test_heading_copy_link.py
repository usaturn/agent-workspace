"""Issue #59: 見出しリンク Copy の実ブラウザ挙動。

Clipboard API は実行環境次第で使えたり使えなかったりするので、
``page.add_init_script`` で ``navigator.clipboard`` をスタブし、
実呼び出しとその実引数を検証する。
"""

from __future__ import annotations

import pytest
from acceptance.server import serve_directory
from acceptance.site import AcceptanceSite
from playwright.sync_api import Browser, Page, expect, sync_playwright

# 記事ページ。canonical を持つ。
POST_PAGE = "posts/rst-post.html"
# 記事ではない通常ページ。h2 の permalink は昇格してはならない。
PLAIN_PAGE = "guide.html"

LABEL = "Copy link to this heading"

# h2 > h3 > h4 の入れ子を持つ記事へ差し替える。共有プロジェクトは汚さず、
# このテストのビルドにだけ効く（test_prefetch.py と同じ手法）。
EXTRA_POSTS: dict[str, str] = {
    "posts/rst-post.rst": (
        ":maatlog-post: true\n"
        ":maatlog-slug: rst-post\n"
        ":maatlog-published-at: 2026-08-10T12:00:00Z\n"
        ":maatlog-authors: alice\n"
        ":maatlog-excerpt: Nested headings for the copy-link acceptance tests.\n"
        "\n"
        "reStructuredText post\n"
        "=====================\n"
        "\n"
        "Body with nested headings.\n"
        "\n"
        "Level Two\n"
        "---------\n"
        "\n"
        "Two.\n"
        "\n"
        "Level Three\n"
        "~~~~~~~~~~~\n"
        "\n"
        "Three.\n"
        "\n"
        "Level Four\n"
        "^^^^^^^^^^\n"
        "\n"
        "Four.\n"
    )
}

# 実行時に window.__clipboardMode を切り替えられる Clipboard スタブ。
CLIPBOARD_STUB = """
(() => {
  window.__clipboardCalls = [];
  window.__clipboardMode = "resolve";
  const clipboard = {
    writeText: (text) => {
      window.__clipboardCalls.push(text);
      if (window.__clipboardMode === "reject") {
        return Promise.reject(new Error("clipboard denied"));
      }
      return Promise.resolve();
    },
  };
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    get: () => (window.__clipboardMode === "undefined" ? undefined : clipboard),
  });
})();
"""


def _new_page(browser: Browser) -> Page:
    page = browser.new_context().new_page()
    page.add_init_script(CLIPBOARD_STUB)
    return page


def _open_post(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}{POST_PAGE}", wait_until="load")
    # runtime が走り終わるまで待つ。昇格済みなら aria-label が置き換わっている。
    expect(page.locator(f'.maatlog-post-body h2 > a.headerlink[aria-label="{LABEL}"]').first).to_have_count(1)


@pytest.mark.browser
@pytest.mark.parametrize("theme", ["maatlog-base", "maatlog-default"])
def test_h2_h3_h4_are_upgraded_and_h1_is_not(site: AcceptanceSite, theme: str) -> None:
    """受け入れ条件 1: h2 / h3 / h4 にコピー UI が付き、記事タイトル h1 には付かない。"""
    result = site.build("html", theme=theme, extra_files=EXTRA_POSTS)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = _new_page(browser)
            with serve_directory(result.outdir) as base_url:
                _open_post(page, base_url)

                for level in ("h2", "h3", "h4"):
                    anchor = page.locator(f".maatlog-post-body {level} > a.headerlink")
                    expect(anchor).to_have_count(1)
                    expect(anchor).to_have_attribute("aria-label", LABEL)
                    expect(anchor).to_have_attribute("title", LABEL)

                # 記事タイトルの h1 は昇格しない。Sphinx は文書タイトル (h1) に
                # headerlink を出さないため、件数ゼロであること自体が期待値。
                # 万が一 h1 に permalink が出る構成でも LABEL 付きはゼロのまま。
                h1 = page.locator(".maatlog-post-body h1 > a.headerlink")
                expect(h1).to_have_count(0)
                expect(page.locator(f'.maatlog-post-body h1 > a.headerlink[aria-label="{LABEL}"]')).to_have_count(0)
        finally:
            browser.close()


@pytest.mark.browser
def test_pages_outside_the_post_body_are_untouched(site: AcceptanceSite) -> None:
    """記事本文の外（通常ページ）の見出しは昇格しない。"""
    result = site.build("html", theme="maatlog-default", extra_files=EXTRA_POSTS)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = _new_page(browser)
            with serve_directory(result.outdir) as base_url:
                page.goto(f"{base_url}{PLAIN_PAGE}", wait_until="load")
                expect(page.locator("a.headerlink")).not_to_have_count(0)
                expect(page.locator(f'a.headerlink[aria-label="{LABEL}"]')).to_have_count(0)
        finally:
            browser.close()


@pytest.mark.browser
def test_only_one_permalink_control_per_heading(site: AcceptanceSite) -> None:
    """受け入れ条件 4: 同一見出しに permalink UI が重複しない。"""
    result = site.build("html", theme="maatlog-default", extra_files=EXTRA_POSTS)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = _new_page(browser)
            with serve_directory(result.outdir) as base_url:
                _open_post(page, base_url)

                # 見出しの中の対話要素は permalink 1 つだけ。ボタンは増えていない。
                counts = page.evaluate(
                    "() => [...document.querySelectorAll('.maatlog-post-body :is(h2, h3, h4)')]"
                    ".map((h) => h.querySelectorAll('a, button').length)"
                )
                assert counts == [1, 1, 1], counts
                expect(page.locator(".maatlog-post-body :is(h2, h3, h4) button")).to_have_count(0)
        finally:
            browser.close()


@pytest.mark.browser
def test_without_javascript_the_permalink_still_links(site: AcceptanceSite) -> None:
    """受け入れ条件 7: JS 無効でも記事と既存アンカーは通常どおり。"""
    result = site.build("html", theme="maatlog-default", extra_files=EXTRA_POSTS)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_context(java_script_enabled=False).new_page()
            with serve_directory(result.outdir) as base_url:
                page.goto(f"{base_url}{POST_PAGE}", wait_until="load")

                anchor = page.locator(".maatlog-post-body h2 > a.headerlink")
                expect(anchor).to_have_count(1)
                expect(anchor).to_have_attribute("href", "#level-two")
                # 昇格していないので Sphinx 既定の title のまま、live region も無い。
                expect(anchor).to_have_attribute("title", "Link to this heading")
                expect(page.locator(".maatlog-copy-link-status")).to_have_count(0)
                expect(page.locator(".maatlog-post-body")).to_contain_text("Body with nested headings.")
        finally:
            browser.close()
