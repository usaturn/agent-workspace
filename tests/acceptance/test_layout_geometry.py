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
