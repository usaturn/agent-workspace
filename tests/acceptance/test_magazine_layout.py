"""Magazine Home のレイアウトを実ブラウザの座標で検証する（Issue #181）。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from acceptance.magazine import ARCHIVE_PAGE, HOME_PAGE, VIEWPORTS, card_boxes, horizontal_overflow
from playwright.sync_api import sync_playwright

if TYPE_CHECKING:
    from acceptance.site import AcceptanceSite

REGRESSION_PAGES = (HOME_PAGE, ARCHIVE_PAGE, "index.html", "posts/mag-lead-en.html")


@pytest.mark.browser
def test_magazine_pages_never_scroll_horizontally(magazine_site: AcceptanceSite) -> None:
    result = magazine_site.build("html", theme="maatlog-default")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            for width, height in VIEWPORTS:
                page = browser.new_page(viewport={"width": width, "height": height})
                try:
                    for relative in REGRESSION_PAGES:
                        page.goto(result.path(relative).resolve().as_uri(), wait_until="load")
                        assert horizontal_overflow(page) == 0, f"{relative}@{width}"
                finally:
                    page.close()
        finally:
            browser.close()


@pytest.mark.browser
def test_magazine_home_renders_every_published_card_in_the_viewport(magazine_site: AcceptanceSite) -> None:
    result = magazine_site.build("html", theme="maatlog-default")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            for width, height in VIEWPORTS:
                page = browser.new_page(viewport={"width": width, "height": height})
                try:
                    page.goto(result.path(HOME_PAGE).resolve().as_uri(), wait_until="load")
                    boxes = card_boxes(page)
                    assert len(boxes) == 12, f"{width}: {len(boxes)} cards"
                    for box in boxes:
                        assert box["width"] > 0 and box["height"] > 0, f"{box['slug']}@{width}"
                        assert box["left"] >= 0, f"{box['slug']}@{width}"
                        assert box["left"] + box["width"] <= width + 1, f"{box['slug']}@{width}"
                finally:
                    page.close()
        finally:
            browser.close()
