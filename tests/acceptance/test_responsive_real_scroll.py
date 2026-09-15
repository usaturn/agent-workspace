"""Infinite Scroll against real generated archive cards (issue #217, task F/T4).

The scroll sites are real ``python -m sphinx`` ON builds with
``maatlog_page_size=4``; the appended cards are the ones the real archive
generated for pages 2 and 3, fetched through the real runtime. Candidate
srcset URLs are checked against the fetched page's own URL (``response.url``
as reported by the ``maatlog:content-added`` event), never treated as a raw
string.
"""

from __future__ import annotations

import re
from collections.abc import Generator
from pathlib import Path
from typing import Final
from urllib.parse import urljoin, urlsplit

import pytest
from acceptance.responsive_image_site import (
    ResponseSample,
    collect_image_responses,
    write_observations,
)
from acceptance.responsive_real_browser import (
    COLLECT_APPENDS_JS,
    MANAGED_SELECTOR,
    appended_batches,
    build_sites,
    candidate_urls,
    card_images_in,
    card_slugs,
    decode_managed,
    expected_srcset,
    fetched_page_file,
    local_candidate_basename,
    new_context,
    page_path,
)
from acceptance.server import serve_directory
from fixtures.responsive_real_build import RealProject, create_project
from playwright.sync_api import Browser, Page, Request, Route, sync_playwright

#: Narrow, short viewport: the four cards of a ``page_size=4`` archive page
#: stack tall enough that the JS-created sentinel starts below
#: ``innerHeight + rootMargin(400px)`` and no autofill can fire before the
#: test scrolls (measured sentinel top ~= 1255px vs threshold 880px).
SCROLL_VIEWPORT: Final = {"width": 390, "height": 480}

#: A basename a browser can fetch without percent-escapes or delimiters.
_URI_SAFE_BASENAME: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")


@pytest.fixture(scope="module")
def browser() -> Generator[Browser, None, None]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch()
        try:
            yield launched
        finally:
            launched.close()


@pytest.fixture(scope="module")
def scroll_sites(tmp_path_factory: pytest.TempPathFactory) -> dict[tuple[str, bool], RealProject]:
    """Five-page archives (18 posts / page_size=4), one per builder."""
    return build_sites(tmp_path_factory.mktemp("real-scroll-sites"), page_size=4)


def _block_pages_beyond_three(page: Page, base: str) -> None:
    """Abort archive fetches for page 4+ so chained autofill cannot overshoot."""

    def gate(route: Route, request: Request) -> None:
        if request.resource_type in {"fetch", "xhr"} and re.search(r"/page/[4-9]", request.url):
            route.abort()
        else:
            route.continue_()

    page.route(f"{base}nested/blog/page/**", gate)


@pytest.mark.browser
@pytest.mark.parametrize("builder", ["html", "dirhtml"])
def test_real_infinite_scroll_pages_two_and_three(
    scroll_sites: dict[tuple[str, bool], RealProject],
    tmp_path: Path,
    browser: Browser,
    builder: str,
) -> None:
    """Cards from real pages 2 and 3 resolve candidates against response.url."""
    project = scroll_sites[builder, True]
    entry = page_path(builder, "nested/blog")
    samples: list[ResponseSample] = []
    observations: list[dict[str, object]] = []
    with serve_directory(project.outdir) as base:
        context = new_context(browser, width=SCROLL_VIEWPORT["width"], height=SCROLL_VIEWPORT["height"])
        try:
            page = context.new_page()
            collect_image_responses(page, samples)
            page.add_init_script(COLLECT_APPENDS_JS)
            _block_pages_beyond_three(page, base)
            page.goto(base + entry, wait_until="load")
            page.wait_for_selector(".maatlog-infinite-sentinel", state="attached")
            for expected_page in (2, 3):
                before = page.locator(".maatlog-post-card").count()
                next_link = page.locator("a.maatlog-pagination-next")
                next_href = next_link.get_attribute("href")
                assert next_href, f"page {expected_page} next link"
                page.locator(".maatlog-infinite-sentinel").scroll_into_view_if_needed()
                page.wait_for_function(
                    "(n) => document.querySelectorAll('.maatlog-post-card').length > n",
                    arg=before,
                )
                batches = appended_batches(page)
                assert len(batches) >= expected_page - 1
                batch = batches[expected_page - 2]
                fetched_url = batch["url"]
                expected_fetched = urljoin(base + entry, next_href)
                assert fetched_url == expected_fetched
                emitted = card_images_in(fetched_page_file(project.outdir, fetched_url))
                appended_slugs = [slug for slug in batch["slugs"] if slug is not None]
                assert appended_slugs, f"page {expected_page} appended nothing"
                for slug in appended_slugs:
                    original = emitted.get(slug)
                    assert original is not None, f"{slug} has no managed image on {fetched_url}"
                    image = page.locator(f'[data-slug="{slug}"] {MANAGED_SELECTOR}')
                    expected = expected_srcset(original["srcset"], fetched_url)
                    assert image.get_attribute("srcset") == expected, slug
                    assert image.get_attribute("src") == urljoin(fetched_url, original["src"]), slug
                    assert image.get_attribute("fetchpriority") != "high", slug
                    observations.append(
                        {
                            "builder": builder,
                            "page": expected_page,
                            "fetched_url": fetched_url,
                            "slug": slug,
                            "expected_srcset": expected,
                        }
                    )
            all_slugs = card_slugs(page)
            assert len(all_slugs) == len(set(all_slugs)), "duplicate card slugs after appends"
            decode_managed(page)
            assert page.locator('img[fetchpriority="high"]').count() <= 1
            for sample in samples:
                assert sample["status"] == 200, sample["url"]
        finally:
            context.close()
    write_observations(tmp_path / "scroll-observations.json", observations)


@pytest.mark.browser
@pytest.mark.parametrize("builder", ["html", "dirhtml"])
def test_archive_pagination_without_js(
    scroll_sites: dict[tuple[str, bool], RealProject],
    browser: Browser,
    builder: str,
) -> None:
    """Without JavaScript the archive paginates by plain links and decodes."""
    project = scroll_sites[builder, True]
    entry = page_path(builder, "nested/blog")
    with serve_directory(project.outdir) as base:
        context = browser.new_context(
            viewport={"width": 1280, "height": 900},
            java_script_enabled=False,
            service_workers="block",
        )
        try:
            page = context.new_page()
            page.goto(base + entry, wait_until="load")
            assert page.locator(".maatlog-infinite-sentinel").count() == 0
            assert page.locator(".maatlog-post-card").count() == 4
            decode_managed(page)
            next_href = page.locator("a.maatlog-pagination-next").get_attribute("href")
            assert next_href
            page.goto(urljoin(base + entry, next_href), wait_until="load")
            assert page.locator(".maatlog-post-card").count() == 4
            decode_managed(page)
            assert page.locator('img[fetchpriority="high"]').count() == 0
        finally:
            context.close()


@pytest.mark.browser
@pytest.mark.parametrize("source_name", ["my photo.png", "a,b.png", "日本語.png", "100%.png"])
def test_generated_basenames_are_uri_safe(tmp_path: Path, browser: Browser, source_name: str) -> None:
    """Whitespace/comma/percent/non-ASCII sources get safe public basenames."""
    project = create_project(
        tmp_path / "site",
        builder="html",
        enabled=True,
        page_size=20,
        source_name=source_name,
    )
    result = project.build()
    assert result.returncode == 0, result.stdout + result.stderr
    samples: list[ResponseSample] = []
    observations: list[dict[str, object]] = []
    with serve_directory(project.outdir) as base:
        context = new_context(browser, width=1280)
        try:
            page = context.new_page()
            collect_image_responses(page, samples)
            page.goto(base + page_path("html", "nested/blog"), wait_until="load")
            decode_managed(page)
            urls = candidate_urls(page)
            seen: set[str] = set()
            for raw in urls:
                absolute = urljoin(base + "nested/blog.html", str(raw))
                basename = local_candidate_basename(absolute)
                assert _URI_SAFE_BASENAME.fullmatch(basename), basename
                if basename not in seen:
                    seen.add(basename)
                    observations.append(
                        {
                            "source_name": source_name,
                            "published_basename": basename,
                            "url": absolute,
                        }
                    )
            assert seen, "no managed candidates observed"
        finally:
            context.close()
    write_observations(tmp_path / "basenames.json", observations)
    for sample in samples:
        if urlsplit(sample["url"]).path.startswith("/_images/maatlog/"):
            assert sample["status"] == 200, sample["url"]
