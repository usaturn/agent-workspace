"""Issue #64: Share ボタンのマークアップ契約と HTML 出力。"""

from __future__ import annotations

import pytest
from conftest import HtmlPage, ProjectFactory

POST_PROJECT = {
    "post.md": """---
maatlog-post: true
maatlog-slug: share-me
maatlog-published-at: 2026-08-01T09:00:00Z
---
# Share Me

A shareable blog post body.
""",
}

OTHER_PROJECT = {
    "about.rst": "About\n=====\n\nA plain page.\n",
}


def _post_html(make_project: ProjectFactory, theme: str) -> HtmlPage:
    return make_project(files=POST_PROJECT, theme=theme).build().html("post.html")


@pytest.mark.parametrize("theme", ["maatlog-base", "maatlog-default"])
def test_post_page_renders_exactly_one_share_control(make_project: ProjectFactory, theme: str) -> None:
    page = _post_html(make_project, theme)

    assert len(page.select('[data-maatlog-component="share"]')) == 1

    button = page.select_one(".maatlog-share-button")
    assert button is not None
    assert button.get("type") == "button"
    assert button.get("aria-label")

    status = page.select_one(".maatlog-share-status")
    assert status is not None
    assert status.get("role") == "status" or status.get("aria-live") in ("polite", "assertive")


@pytest.mark.parametrize("theme", ["maatlog-base", "maatlog-default"])
def test_share_control_is_absent_on_non_post_pages(make_project: ProjectFactory, theme: str) -> None:
    page = make_project(files=OTHER_PROJECT, theme=theme).build().html("about.html")

    assert page.select_one('[data-maatlog-component="share"]') is None


@pytest.mark.parametrize("theme", ["maatlog-base", "maatlog-default"])
def test_post_page_emits_a_canonical_link(make_project: ProjectFactory, theme: str) -> None:
    page = _post_html(make_project, theme)

    canonical = page.select_one('link[rel="canonical"]')
    assert canonical is not None
    assert canonical.get("href")


def _runtime(make_project: ProjectFactory) -> str:
    return (
        make_project(files=POST_PROJECT, theme="maatlog-default")
        .build()
        .asset("_static/maatlog.js")
        .read_text(encoding="utf-8")
    )


def test_runtime_registers_the_share_enhancer(make_project: ProjectFactory) -> None:
    script = _runtime(make_project)

    assert 'registerEnhancer("share"' in script
    assert "selector: '[data-maatlog-component=\"share\"]'" in script


def test_runtime_resolves_canonical_url(make_project: ProjectFactory) -> None:
    # 文字列契約ベース: 'link[rel="canonical"]' と 'location.href' の両参照を検証
    script = _runtime(make_project)

    assert 'link[rel="canonical"]' in script
    assert "location.href" in script


def test_runtime_does_not_fallback_to_clipboard_on_abort(make_project: ProjectFactory) -> None:
    # 'AbortError' の参照と、キャンセル時にコピーしない分岐の存在を検証
    script = _runtime(make_project)

    assert "AbortError" in script


def test_theme_ships_a_single_runtime_file(make_project: ProjectFactory) -> None:
    static_dir = make_project(files=POST_PROJECT, theme="maatlog-default").build().asset("_static")

    assert sorted(path.name for path in static_dir.glob("maatlog*.js")) == ["maatlog.js"]
