"""Real-browser geometry for real responsive-image builds (issue #217, task F/T4).

Sites come from real ``python -m sphinx`` runs via
``fixtures.responsive_real_build`` -- nothing is injected into the output.
The slot expectations never copy the policy formulas: each page only chooses
its precision class (``exact`` for the default theme's real card/post
layouts, ``fallback`` for standalone/base/override surfaces).
"""

from __future__ import annotations

from collections.abc import Generator, Iterable
from pathlib import Path
from typing import Final

import pytest
from acceptance.responsive_image_site import MAIN_WIDTHS, WIDTHS, write_observations
from acceptance.responsive_real_browser import (
    MANAGED_SELECTOR,
    CardState,
    Color,
    GeometryObservation,
    assert_geometry,
    build_sites,
    capture_geometry,
    card_states,
    decode_fallback,
    decode_managed,
    managed_states,
    new_context,
    open_page,
    page_overflow,
    page_path,
)
from acceptance.server import serve_directory
from fixtures.responsive_real_build import RealProject, create_project
from fixtures.responsive_real_project import project_files
from playwright.sync_api import Browser, sync_playwright

#: Pages whose managed images use the default theme's exact slot formulas.
EXACT_PAGES: Final = ("index", "nested/blog", "posts/p01")
#: Standalone-presentation pages: the conservative ``100vw`` fallback.
FALLBACK_PAGES: Final = ("listing", "nested/blog/author/alice")
BOUNDARY_WIDTHS: Final = [width for width in WIDTHS if width not in MAIN_WIDTHS]


@pytest.fixture(scope="module")
def browser() -> Generator[Browser, None, None]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch()
        try:
            yield launched
        finally:
            launched.close()


@pytest.fixture(scope="module")
def sites(tmp_path_factory: pytest.TempPathFactory) -> dict[tuple[str, bool], RealProject]:
    """html/dirhtml x OFF/ON real builds, made once for the whole module."""
    return build_sites(tmp_path_factory.mktemp("real-sites"))


def _observe_pages(
    browser: Browser,
    project: RealProject,
    *,
    pages: Iterable[tuple[str, str]],
    width: int,
    height: int = 900,
    dpr: float = 1,
    color: Color = "light",
) -> list[GeometryObservation]:
    """Visit *pages* on the built site and capture slot observations."""
    observations: list[GeometryObservation] = []
    with serve_directory(project.outdir) as base:
        context = new_context(browser, width=width, height=height, dpr=dpr, color=color)
        try:
            for docname, precision in pages:
                with open_page(context, base + page_path(project.builder, docname)) as page:
                    assert page_overflow(page) <= 1, docname
                    decode_managed(page)
                    decode_fallback(page)
                    observations.extend(
                        capture_geometry(page, viewport_width=width, precision=precision, docname=docname)
                    )
        finally:
            context.close()
    return observations


def _assert_all(observations: list[GeometryObservation]) -> None:
    assert observations, "no managed images observed"
    for observation in observations:
        assert_geometry(observation)
        # The spec'd "first-6 eager then lazy" rule wins over the generic
        # "initial viewport is never lazy" check: at 2560px the three-column
        # archive grid shows grid_index 6-8 above the 900px fold while spec
        # still mandates lazy for them (recorded in the task-4 report).
        if observation["in_initial_viewport"] and observation["grid_index"] < 6:
            assert observation["loading"] == "eager", (
                observation["docname"],
                observation["slug"],
                observation["loading"],
            )


@pytest.mark.browser
@pytest.mark.parametrize("builder", ["html", "dirhtml"])
@pytest.mark.parametrize("color", ["light", "dark"])
@pytest.mark.parametrize("dpr", [1, 2])
@pytest.mark.parametrize("width", MAIN_WIDTHS)
def test_main_viewports_geometry(
    sites: dict[tuple[str, bool], RealProject],
    tmp_path: Path,
    browser: Browser,
    builder: str,
    width: int,
    dpr: int,
    color: Color,
) -> None:
    """Every usage decodes and keeps its slot at the six main widths."""
    project = sites[builder, True]
    pages = [(docname, "exact") for docname in EXACT_PAGES] + [(docname, "fallback") for docname in FALLBACK_PAGES]
    observations = _observe_pages(browser, project, pages=pages, width=width, dpr=dpr, color=color)
    meta = {
        "builder": builder,
        "theme": "maatlog-default",
        "color_scheme": color,
        "dpr": dpr,
        "viewport": {"width": width, "height": 900},
    }
    write_observations(tmp_path / "observations.json", [{**meta, **dict(o)} for o in observations])
    _assert_all(observations)


@pytest.mark.browser
@pytest.mark.parametrize("builder", ["html", "dirhtml"])
@pytest.mark.parametrize("width", BOUNDARY_WIDTHS)
def test_boundary_widths_geometry(
    sites: dict[tuple[str, bool], RealProject],
    tmp_path: Path,
    browser: Browser,
    builder: str,
    width: int,
) -> None:
    """Threshold +-1px widths keep the exact slots on home and archive."""
    project = sites[builder, True]
    observations = _observe_pages(
        browser,
        project,
        pages=(("index", "exact"), ("nested/blog", "exact")),
        width=width,
    )
    write_observations(
        tmp_path / "observations.json",
        [{"builder": builder, "viewport_width": width, **dict(o)} for o in observations],
    )
    _assert_all(observations)


@pytest.mark.browser
@pytest.mark.parametrize("featured", [1, 3])
def test_featured_count_geometry(
    sites: dict[tuple[str, bool], RealProject],
    archive_count_sites: dict[int, RealProject],
    tmp_path: Path,
    browser: Browser,
    featured: int,
) -> None:
    """Featured strips of 1 vs 3 cards keep exact slots and lead order.

    ``maatlog_featured_posts`` pads to FEATURED_LIMIT=3 whenever enough posts
    exist, so the 1-card featured strip needs the single-post site.
    """
    project = sites["html", True] if featured == 3 else archive_count_sites[1]
    observations = _observe_pages(browser, project, pages=(("index", "exact"),), width=1280)
    write_observations(tmp_path / "observations.json", [dict(o) for o in observations])
    _assert_all(observations)
    with serve_directory(project.outdir) as base:
        context = new_context(browser, width=1280)
        try:
            with open_page(context, base + page_path("html", "index")) as page:
                states = card_states(page)
                featured_cards = [s for s in states if s["variant"] in ("lead", "secondary")]
                assert len(featured_cards) == featured
                assert featured_cards[0]["variant"] == "lead"
                assert featured_cards[0]["slug"] == "p01"
                if featured == 3:
                    assert [s["slug"] for s in featured_cards] == ["p01", "p02", "p03"]
        finally:
            context.close()


@pytest.fixture(scope="module")
def no_rail_site(tmp_path_factory: pytest.TempPathFactory) -> RealProject:
    """A real build whose post pages render without the right rail."""
    stripped: dict[str, str | bytes] = {}
    for name, content in project_files().items():
        if isinstance(content, str) and name.startswith("posts/"):
            for field in (
                "maatlog-authors: [alice]\n",
                "maatlog-tags: [integration]\n",
                "maatlog-categories: [photos]\n",
            ):
                content = content.replace(field, "")
        stripped[name] = content
    project = create_project(
        tmp_path_factory.mktemp("no-rail") / "html",
        builder="html",
        enabled=True,
        page_size=20,
        files=stripped,
        config={
            "maatlog_authors": {},
            "maatlog_author_profiles": {},
            "maatlog_default_author": None,
        },
    )
    result = project.build()
    assert result.returncode == 0, result.stdout + result.stderr
    return project


@pytest.mark.browser
def test_no_rail_geometry(no_rail_site: RealProject, tmp_path: Path, browser: Browser) -> None:
    """The no-rail post layout still keeps exact slots."""
    observations: list[GeometryObservation] = []
    with serve_directory(no_rail_site.outdir) as base:
        context = new_context(browser, width=1280)
        try:
            with open_page(context, base + page_path("html", "posts/p01")) as page:
                assert "maatlog-layout-has-rail" not in (page.content() or "")
                decode_managed(page)
                observations = capture_geometry(page, viewport_width=1280, precision="exact", docname="posts/p01")
        finally:
            context.close()
    write_observations(tmp_path / "observations.json", [dict(o) for o in observations])
    _assert_all(observations)


def _post_only_files(count: int) -> dict[str, str | bytes]:
    """Exactly *count* real posts plus their image sources and a minimal home."""
    files = project_files(post_count=max(count, 3))
    posts = {f"posts/p{index:02d}.md" for index in range(1, count + 1)}
    kept = {name: content for name, content in files.items() if name in posts or not name.endswith((".rst", ".md"))}
    entries = "\n".join(f"   posts/p{index:02d}" for index in range(1, count + 1))
    kept["index.rst"] = f"Home\n====\n\n.. toctree::\n   :hidden:\n\n{entries}\n"
    return kept


@pytest.fixture(scope="module")
def archive_count_sites(tmp_path_factory: pytest.TempPathFactory) -> dict[int, RealProject]:
    sites: dict[int, RealProject] = {}
    for count in (1, 2, 4, 9):
        project = create_project(
            tmp_path_factory.mktemp(f"archive-{count}") / "html",
            builder="html",
            enabled=True,
            page_size=20,
            files=_post_only_files(count),
            config={"maatlog_featured_posts": []},
        )
        result = project.build()
        assert result.returncode == 0, result.stdout + result.stderr
        sites[count] = project
    return sites


@pytest.mark.browser
@pytest.mark.parametrize("count", [1, 2, 4, 9])
def test_archive_count_geometry(
    archive_count_sites: dict[int, RealProject],
    tmp_path: Path,
    browser: Browser,
    count: int,
) -> None:
    """1/2/4/9-card archive grids keep exact slots and newest-first order."""
    project = archive_count_sites[count]
    observations: list[GeometryObservation] = []
    with serve_directory(project.outdir) as base:
        context = new_context(browser, width=1280)
        try:
            with open_page(context, base + page_path("html", "nested/blog")) as page:
                assert page_overflow(page) <= 1
                assert page.locator(".maatlog-post-card").count() == count
                assert page.locator(".maatlog-infinite-sentinel").count() == 0
                slugs = [s["slug"] for s in card_states(page)]
                assert slugs == [f"p{index:02d}" for index in range(count, 0, -1)]
                decode_managed(page)
                observations = capture_geometry(page, viewport_width=1280, precision="exact", docname="nested/blog")
        finally:
            context.close()
    write_observations(tmp_path / "observations.json", [dict(o) for o in observations])
    assert len(observations) == count
    _assert_all(observations)


@pytest.fixture(scope="module")
def base_theme_site(tmp_path_factory: pytest.TempPathFactory) -> RealProject:
    project = create_project(
        tmp_path_factory.mktemp("base-theme") / "html",
        builder="html",
        enabled=True,
        page_size=20,
        config={"html_theme": "maatlog-base"},
    )
    result = project.build()
    assert result.returncode == 0, result.stdout + result.stderr
    return project


@pytest.mark.browser
def test_base_theme_fallback_geometry(base_theme_site: RealProject, tmp_path: Path, browser: Browser) -> None:
    """maatlog-base emits the conservative ``100vw`` slot everywhere."""
    observations = _observe_pages(
        browser,
        base_theme_site,
        pages=(
            ("index", "fallback"),
            ("nested/blog", "fallback"),
            ("posts/p01", "fallback"),
        ),
        width=1280,
    )
    write_observations(tmp_path / "observations.json", [dict(o) for o in observations])
    _assert_all(observations)
    assert all(o["sizes"] == "100vw" for o in observations)


_OVERRIDE_POLICY: Final = """\
{% macro image_sizes(usage, presentation='standalone', has_rail=none, featured_count=0) -%}
{{ '321px' if usage == 'post-top' else '123px' }}{%- endmacro %}
{% macro image_loading(usage, early=true) -%}eager{%- endmacro %}
{% macro image_fetchpriority(usage, high=false) -%}auto{%- endmacro %}
"""


@pytest.fixture(scope="module")
def override_theme_site(tmp_path_factory: pytest.TempPathFactory) -> RealProject:
    """A third-party theme (inherits-base, api 1.22) overriding image-policy."""
    files = project_files()
    files["_override_theme/theme.conf"] = "[theme]\ninherit = maatlog-base\nstylesheet = maatlog.css\n"
    files["_override_theme/maatlog-theme.toml"] = '[maatlog]\napi = "1.22"\nimplementation = "inherits-base"\n'
    files["_override_theme/maatlog/components/image-policy.html"] = _OVERRIDE_POLICY
    project = create_project(
        tmp_path_factory.mktemp("override-theme") / "html",
        builder="html",
        enabled=True,
        page_size=20,
        files=files,
        config={"html_theme": "inherits-base"},
    )
    conf = project.srcdir / "conf.py"
    conf.write_text(
        conf.read_text(encoding="utf-8")
        + "\ndef setup(app):\n"
        + "    from pathlib import Path\n"
        + "    app.add_html_theme('inherits-base',"
        + " str(Path(__file__).resolve().parent / '_override_theme'))\n",
        encoding="utf-8",
    )
    result = project.build()
    assert result.returncode == 0, result.stdout + result.stderr
    return project


@pytest.mark.browser
def test_third_party_override_geometry(override_theme_site: RealProject, tmp_path: Path, browser: Browser) -> None:
    """The override policy (321px post-top / 123px else) reaches the browser."""
    policy: dict[str, list[dict[str, str | None]]] = {}
    with serve_directory(override_theme_site.outdir) as base:
        context = new_context(browser, width=1280)
        try:
            for docname in ("posts/p01", "index"):
                with open_page(context, base + page_path("html", docname)) as page:
                    decode_managed(page)
                    for record in capture_geometry(page, viewport_width=1280, precision="fallback", docname=docname):
                        expected = 321.0 if record["css_class"] == "maatlog-post-top-image-img" else 123.0
                        policy.setdefault(docname, []).append(
                            {"css_class": record["css_class"], "sizes": record["sizes"]}
                        )
                        assert record["sizes"] == f"{expected:.0f}px", record["sizes"]
                        assert abs(record["evaluated_sizes"] - expected) <= 1
                        assert record["loading"] == "eager"
                        assert record["fetchpriority"] == "auto"
                        assert record["current_src_in_candidates"]
        finally:
            context.close()
    write_observations(tmp_path / "override-policy.json", [policy])


@pytest.mark.browser
@pytest.mark.parametrize("builder", ["html", "dirhtml"])
@pytest.mark.parametrize("width", [390, 1280])
def test_no_javascript_decodes(
    sites: dict[tuple[str, bool], RealProject],
    browser: Browser,
    builder: str,
    width: int,
) -> None:
    """With JavaScript disabled every managed image still decodes."""
    project = sites[builder, True]
    with serve_directory(project.outdir) as base:
        context = browser.new_context(
            viewport={"width": width, "height": 900},
            java_script_enabled=False,
            service_workers="block",
        )
        try:
            for docname in ("index", "nested/blog", "posts/p01"):
                with open_page(context, base + page_path(builder, docname)) as page:
                    decode_managed(page)
                    decode_fallback(page)
                    assert page.locator(".maatlog-infinite-sentinel").count() == 0
        finally:
            context.close()


def _assert_grid_loading(state: CardState) -> None:
    """The spec'd first-6-eager/then-lazy rule for one grid card."""
    if state["has_image"] and state["grid_index"] >= 0:
        expected = "eager" if state["grid_index"] < 6 else "lazy"
        assert state["loading"] == expected, (state["slug"], state["grid_index"])


@pytest.mark.browser
@pytest.mark.parametrize("builder", ["html", "dirhtml"])
@pytest.mark.parametrize("height", [720, 900])
def test_top_roles_and_priority(
    sites: dict[tuple[str, bool], RealProject],
    tmp_path: Path,
    browser: Browser,
    builder: str,
    height: int,
) -> None:
    """Post-top/representative/home-lead priority roles on real output."""
    project = sites[builder, True]
    observations: list[dict[str, object]] = []
    with serve_directory(project.outdir) as base:
        context = new_context(browser, width=1280, height=height)
        try:
            for docname in ("posts/p01", "top-only", "representative-only", "no-image"):
                with open_page(context, base + page_path(builder, docname)) as page:
                    assert page_overflow(page) <= 1, docname
                    if page.locator(MANAGED_SELECTOR).count():
                        decode_managed(page)
                    states = managed_states(page)
                    observations.append({"docname": docname, "images": states})
                    highs = [s for s in states if s["fetchpriority"] == "high"]
                    assert len(highs) <= 1, docname
                    for state in states:
                        if state["top"] < height and state["bottom"] > 0:
                            assert state["loading"] == "eager", (docname, state)
                    if docname == "posts/p01":
                        top = next(s for s in states if "top-image" in s["css_class"])
                        hero = next(s for s in states if "hero" in s["css_class"])
                        assert top["fetchpriority"] == "high"
                        assert hero["fetchpriority"] == "auto"
                    elif docname == "top-only":
                        assert len(states) == 1 and states[0]["fetchpriority"] == "high"
                    elif docname == "representative-only":
                        assert len(states) == 1 and states[0]["fetchpriority"] == "high"
                    else:
                        assert not states
            with open_page(context, base + page_path(builder, "index")) as page:
                decode_managed(page)
                states = card_states(page)
                observations.append({"docname": "index", "cards": states})
                assert page.locator('img[fetchpriority="high"]').count() == 1
                lead = states[0]
                assert lead["variant"] == "lead" and lead["fetchpriority"] == "high"
                for state in states:
                    if state["variant"] == "secondary":
                        assert state["loading"] == "eager"
                        assert state["fetchpriority"] == "auto"
                    _assert_grid_loading(state)
            with open_page(context, base + page_path(builder, "nested/blog")) as page:
                decode_managed(page)
                states = card_states(page)
                observations.append({"docname": "nested/blog", "cards": states})
                assert page.locator('img[fetchpriority="high"]').count() == 0
                for state in states:
                    _assert_grid_loading(state)
            for docname in ("listing", "nested/blog/author/alice"):
                with open_page(context, base + page_path(builder, docname)) as page:
                    decode_managed(page)
                    states = card_states(page)
                    observations.append({"docname": docname, "cards": states})
                    assert page.locator('img[fetchpriority="high"]').count() == 0
                    for state in states:
                        if state["has_image"]:
                            assert state["loading"] == "eager", (docname, state["slug"])
                            assert state["fetchpriority"] == "auto", (docname, state["slug"])
        finally:
            context.close()
    write_observations(tmp_path / "observations.json", observations)


@pytest.mark.browser
@pytest.mark.parametrize("builder", ["html", "dirhtml"])
def test_off_builds_decode(sites: dict[tuple[str, bool], RealProject], browser: Browser, builder: str) -> None:
    """OFF builds carry no managed images; every emitted image still decodes."""
    project = sites[builder, False]
    with serve_directory(project.outdir) as base:
        context = new_context(browser, width=1280)
        try:
            for docname in ("index", "nested/blog", "posts/p01"):
                with open_page(context, base + page_path(builder, docname)) as page:
                    assert page.locator(MANAGED_SELECTOR).count() == 0
                    assert decode_fallback(page) > 0, docname
                    assert page_overflow(page) <= 1
        finally:
            context.close()
