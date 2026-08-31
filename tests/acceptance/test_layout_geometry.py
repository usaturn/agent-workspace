from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict, cast

import pytest
from playwright.sync_api import Page, sync_playwright

if TYPE_CHECKING:
    from acceptance.site import AcceptanceSite

WIDE_VIEWPORTS = ((1280, 720), (1920, 1080), (2560, 1440))
REPRESENTATIVE_PAGES = (
    "index.html",
    "guide.html",
    "blog.html",
    "posts/rst-post.html",
)


class LayoutMetrics(TypedDict):
    overflow: int
    main_left: int
    main_width: int
    main_center: int
    viewport_center: int


def _layout_metrics(page: Page) -> LayoutMetrics:
    return cast(
        LayoutMetrics,
        page.evaluate(
            """() => {
              const main = document.querySelector('.maatlog-layout-main').getBoundingClientRect();
              return {
                overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                main_left: Math.round(main.left),
                main_width: Math.round(main.width),
                main_center: Math.round(main.left + main.width / 2),
                viewport_center: Math.round(document.documentElement.clientWidth / 2),
              };
            }"""
        ),
    )


def _element_width(page: Page, selector: str) -> int:
    return cast(
        int,
        page.locator(selector).evaluate(
            "element => Math.round(element.getBoundingClientRect().width)"
        ),
    )


@pytest.mark.browser
def test_wide_main_geometry_is_independent_of_toc_state(site: AcceptanceSite) -> None:
    result = site.build("html", theme="maatlog-default")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            for width, height in WIDE_VIEWPORTS:
                page = browser.new_page(viewport={"width": width, "height": height})
                try:
                    metrics_by_page: dict[str, LayoutMetrics] = {}
                    for relative in REPRESENTATIVE_PAGES:
                        page.goto(result.path(relative).resolve().as_uri(), wait_until="load")
                        metrics = _layout_metrics(page)
                        metrics_by_page[relative] = metrics
                        assert metrics["overflow"] == 0, relative
                        assert abs(metrics["main_width"] - 800) <= 1, relative
                        assert abs(metrics["main_center"] - metrics["viewport_center"]) <= 1, relative

                    positions = {
                        (metrics["main_left"], metrics["main_width"], metrics["main_center"])
                        for metrics in metrics_by_page.values()
                    }
                    assert len(positions) == 1
                finally:
                    page.close()
        finally:
            browser.close()


@pytest.mark.browser
def test_wide_content_uses_distinct_container_and_prose_widths(site: AcceptanceSite) -> None:
    result = site.build("html", theme="maatlog-default")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        try:
            page.goto(result.path("index.html").resolve().as_uri(), wait_until="load")
            assert abs(_element_width(page, ".maatlog-post-list") - 800) <= 1

            page.goto(result.path("guide.html").resolve().as_uri(), wait_until="load")
            assert _element_width(page, ".body") <= 672

            page.goto(result.path("blog.html").resolve().as_uri(), wait_until="load")
            assert abs(_element_width(page, ".maatlog-archive") - 800) <= 1
            assert abs(_element_width(page, ".maatlog-archive .maatlog-post-list") - 768) <= 1

            page.goto(result.path("posts/rst-post.html").resolve().as_uri(), wait_until="load")
            assert abs(_element_width(page, ".maatlog-post") - 800) <= 1
            assert _element_width(page, ".maatlog-post-body") <= 672
        finally:
            page.close()
            browser.close()


@pytest.mark.browser
@pytest.mark.parametrize(("width", "height"), [(1024, 768), (768, 1024)])
def test_responsive_pages_have_no_horizontal_overflow(
    site: AcceptanceSite, width: int, height: int
) -> None:
    result = site.build("html", theme="maatlog-default")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": height})
        try:
            for relative in REPRESENTATIVE_PAGES:
                page.goto(result.path(relative).resolve().as_uri(), wait_until="load")
                metrics = _layout_metrics(page)
                assert metrics["overflow"] == 0, relative
                assert metrics["main_width"] <= width, relative

            page.goto(result.path("index.html").resolve().as_uri(), wait_until="load")
            assert _element_width(page, ".maatlog-post-list") <= _element_width(page, ".body")
        finally:
            page.close()
            browser.close()
