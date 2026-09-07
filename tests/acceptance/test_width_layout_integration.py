"""Issue #205: 内容幅（B/#203）× layout shell（C/#204）の結合回帰。

B と C の単体契約を丸写しせず、両者が合成されて初めて現れる境界だけを検証する。
測定規則は Spec §4.6 C4（境界一致 2 CSS px、document 横 overflow 1 CSS px、
border-box を getBoundingClientRect で測る）。fixture は読み取り専用（#202 凍結）。
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from acceptance.width_contract import (
    CODE_OUTER_PLAIN,
    EDGE_TOLERANCE_PX,
    OVERFLOW_TOLERANCE_PX,
    REFERENCE_BOX_POST,
    WRAPPER_SELECTOR,
    measure_edges,
)
from playwright.sync_api import sync_playwright

# 注: import は各 Task が実際に使う名前だけを段階的に追加する（ruff F401 対策）。
# Task 2 で REFERENCE_BOX_NORMAL / measure_reference_box / ProjectFactory、
# Task 4 で CONTRACT_VIEWPORTS を追加する。

if TYPE_CHECKING:
    from acceptance.conftest import AcceptanceSite
    from acceptance.width_contract import ElementEdges
    from playwright.sync_api import Page

POST_PAGE = "posts/width-post.html"
NORMAL_PAGE = "normal.html"
TABLES_PAGE = "tables.html"
CODE_PAGE = "code.html"
PROSE_PAGE = "prose.html"

#: T6 の実画面証拠（補助。合否判定は常に数値 assertion）。実パスを ledger に記録する。
EVIDENCE_DIR = Path("/tmp/issue-205-evidence")

#: rail の出ない最小 2 列 shell（C の実証済みパターンを踏襲。100% は D の追加）。
NO_RAIL_FILES = {"about.rst": "About\n=====\n\nA plain page that is not a post.\n"}
NO_RAIL_CONFIG: dict[str, object] = {
    "maatlog_default_author": None,
    "maatlog_content_width": "100%",
}


# Task 2 (T3) で使用するまでの一時抑制。Task 2 で最初の使用箇所が追加されたらこの ignore を外す。
def _aligned(a: ElementEdges, b: ElementEdges) -> None:  # pyright: ignore[reportUnusedFunction]
    assert abs(a["left"] - b["left"]) <= EDGE_TOLERANCE_PX, (a, b)
    assert abs(a["right"] - b["right"]) <= EDGE_TOLERANCE_PX, (a, b)


def _inside(box: ElementEdges, reference: ElementEdges) -> None:
    assert box["left"] >= reference["left"] - EDGE_TOLERANCE_PX, (box, reference)
    assert box["right"] <= reference["right"] + EDGE_TOLERANCE_PX, (box, reference)


def _shell_metrics(page: Page) -> dict[str, Any]:
    """shell・main・rail・本文 prose の合成ボックスを 1 回の evaluate で測る。"""
    return cast(
        dict[str, Any],
        page.evaluate(
            """() => {
              const box = (selector) => {
                const element = document.querySelector(selector);
                return element ? element.getBoundingClientRect() : null;
              };
              const layoutEl = document.querySelector('.maatlog-layout');
              const mainEl = document.querySelector('.maatlog-layout-main');
              const layout = box('.maatlog-layout');
              const main = box('.maatlog-layout-main');
              const rail = box('.maatlog-right-rail');
              const prose =
                box('.maatlog-post-body section > p') ||
                box('.maatlog-layout-page-normal .body section > p') ||
                box('.maatlog-layout-page-normal .body p');
              const gap = layoutEl
                ? parseFloat(getComputedStyle(layoutEl).columnGap
                    || getComputedStyle(layoutEl).gap)
                : NaN;
              const cap = mainEl
                ? parseFloat(getComputedStyle(mainEl).maxWidth)
                : NaN;
              const pad = layoutEl
                ? parseFloat(getComputedStyle(layoutEl).paddingLeft)
                : NaN;
              const round = (value) => (value == null ? null : Math.round(value));
              return {
                overflow: document.documentElement.scrollWidth
                  - document.documentElement.clientWidth,
                viewport: document.documentElement.clientWidth,
                hasRail: Boolean(document.querySelector('.maatlog-layout-has-rail')),
                layoutLeft: round(layout && layout.left),
                layoutRight: round(layout && layout.right),
                layoutWidth: round(layout && layout.width),
                layoutPadding: Number.isFinite(pad) ? Math.round(pad) : null,
                mainLeft: round(main && main.left),
                mainRight: round(main && main.right),
                mainWidth: round(main && main.width),
                mainCap: Number.isFinite(cap) ? Math.round(cap) : null,
                railLeft: round(rail && rail.left),
                railWidth: round(rail && rail.width),
                proseRight: round(prose && prose.right),
                proseWidth: round(prose && prose.width),
                gap: Number.isFinite(gap) ? Math.round(gap) : null,
              };
            }"""
        ),
    )


@pytest.mark.browser
@pytest.mark.parametrize("value", ["100%", "clamp(42rem, 70vw, 90rem)"])
def test_content_width_never_escapes_capped_main(width_contract_site: AcceptanceSite, value: str) -> None:
    """T1（C2×C5、AC2/AC3/AC4）: cap 到達域で本文 4 種が main を突き抜けない。

    3840 では clamp(42rem, 70vw, 90rem) = 1440px、参照ボックスは capped main
    （約 1152px）より狭いため、% も CSS 関数も main 内で解決されなければならない。
    """
    result = width_contract_site.build(
        "html",
        theme="maatlog-default",
        config_overrides={"maatlog_content_width": value},
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 3840, "height": 2160})
        try:
            page.goto(result.path(POST_PAGE).resolve().as_uri(), wait_until="load")
            metrics = _shell_metrics(page)
            prose = measure_edges(page, f"{REFERENCE_BOX_POST} section > p")
            heading = measure_edges(page, f"{REFERENCE_BOX_POST} section > h2")
            wrapper = measure_edges(page, f"{REFERENCE_BOX_POST} {WRAPPER_SELECTOR}")
            code = measure_edges(page, f"{REFERENCE_BOX_POST} {CODE_OUTER_PLAIN}")
            main = measure_edges(page, ".maatlog-layout-main")
            assert metrics["mainCap"] is not None and main and prose and heading and wrapper and code
            assert main["width"] <= metrics["mainCap"] + EDGE_TOLERANCE_PX, (main, metrics)
            for box in (prose, heading, wrapper, code):
                _inside(box, main)
            assert metrics["overflow"] <= OVERFLOW_TOLERANCE_PX, metrics
        finally:
            page.close()
            browser.close()


@pytest.mark.browser
def test_viewport_growth_is_absorbed_outside_the_shell(
    width_contract_site: AcceptanceSite,
) -> None:
    """T2（C6×C2、AC4）: 4K の viewport 増分は shell 外部の余白が吸収する。

    shell は中央寄せ、main は cap 以下、既定 content width（clamp 上限 60rem=960px）
    は 4K の capped main（72rem=1152px）より狭く、残り幅は意図した余白。
    """
    result = width_contract_site.build("html", theme="maatlog-default")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 3840, "height": 2160})
        try:
            page.goto(result.path(POST_PAGE).resolve().as_uri(), wait_until="load")
            metrics = _shell_metrics(page)
            assert metrics["hasRail"] is True, metrics
            assert metrics["overflow"] <= OVERFLOW_TOLERANCE_PX, metrics
            left = metrics["layoutLeft"]
            right = metrics["viewport"] - metrics["layoutRight"]
            assert abs(left - right) <= EDGE_TOLERANCE_PX, metrics
            # 外側余白は layout padding（gutter）より大きい = viewport 増分の吸収先
            assert left > (metrics["layoutPadding"] or 0) + EDGE_TOLERANCE_PX, metrics
            assert metrics["mainWidth"] <= metrics["mainCap"] + EDGE_TOLERANCE_PX, metrics
            # 本文は main より狭い（残り幅は意図した余白として区別される）
            assert metrics["proseWidth"] < metrics["mainWidth"] - EDGE_TOLERANCE_PX, metrics
        finally:
            page.close()
            browser.close()
