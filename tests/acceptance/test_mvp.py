"""MaatLog MVP acceptance scenarios A1–A12 (Spec 06 §6)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from acceptance.site import AcceptanceSite

UNPUBLISHED = ("draft", "scheduled", "expired")


def test_a01_parser_parity(site: AcceptanceSite) -> None:
    """A1: equivalent reST / MyST posts share public Post semantics."""
    result = site.build("html")
    assert site.semantic_post(result, "posts/rst-post") == site.semantic_post(result, "posts/md-post")
    # Titles and taxonomies must also align in rendered public archives.
    archive = result.html("blog/tag/sphinx.html")
    assert archive.select_one('.maatlog-post-card[data-slug="rst-post"]')
    assert archive.select_one('.maatlog-post-card[data-slug="md-post"]')


def test_a02_documents_coexist(site: AcceptanceSite) -> None:
    """A2: normal docs, posts, and autodoc share one source tree and search index."""
    result = site.build("html")
    assert result.exists("index.html")
    assert result.exists("api.html")
    assert result.exists("guide.html")
    assert result.exists("posts/rst-post.html")
    assert result.exists("posts/md-post.html")
    assert result.search_index_contains("reStructuredText post")
    assert result.search_index_contains("API reference") or result.search_index_contains("greet")
    assert result.config_value("html_search_language") == "ja"
    # Autodoc page exposes the sample symbol.
    assert "greet" in result.text("api.html")


def test_a03_unpublished_posts_are_excluded(site: AcceptanceSite) -> None:
    """A3: draft / scheduled / expired never appear on public surfaces."""
    result = site.build("html")
    surfaces = site.public_surfaces(result)
    for slug in UNPUBLISHED:
        assert slug not in surfaces.published_slugs
        assert not surfaces.contains_slug(slug)

    # Explicit surface checks: all archive, taxonomy archives, directive, neighbors, Atom.
    assert result.exists("blog.html")
    blog = result.html("blog.html")
    for slug in UNPUBLISHED:
        assert blog.select_one(f'.maatlog-post-card[data-slug="{slug}"]') is None

    for path in (
        "blog/tag/sphinx.html",
        "blog/category/engineering.html",
        "blog/author/alice.html",
        "blog/month/2026-08.html",
    ):
        page = result.html(path)
        for slug in UNPUBLISHED:
            assert page.select_one(f'.maatlog-post-card[data-slug="{slug}"]') is None
            assert slug not in page.text or f'data-slug="{slug}"' not in page.text

    index = result.html("index.html")
    cards = index.select(".maatlog-post-list .maatlog-post-card")
    card_slugs = {attrs.get("data-slug") for attrs in cards}
    assert card_slugs == {"rst-post", "md-post"}

    for post_path in ("posts/rst-post.html", "posts/md-post.html"):
        nav = result.html(post_path)
        nav_text = nav.text
        for slug in UNPUBLISHED:
            assert f"/{slug}" not in nav_text
            assert f"{slug}.html" not in nav_text

    for atom_path in (
        "blog/atom.xml",
        "blog/tag/sphinx/atom.xml",
        "blog/category/engineering/atom.xml",
        "blog/author/alice/atom.xml",
        "blog/month/2026-08/atom.xml",
    ):
        feed = site.atom(result, atom_path)
        for slug in UNPUBLISHED:
            assert not feed.contains_slug(slug)
            assert slug not in feed.titles


def test_a04_invalid_metadata_is_actionable(site: AcceptanceSite) -> None:
    """A4: duplicate slug fails with stable code and source location."""
    error = site.build_invalid("duplicate-slug")
    text = str(error)
    assert "[maatlog.slug.duplicate]" in text
    assert "duplicate.rst" in text
    assert "rst-post.rst" in text
    assert "field=maatlog-slug" in text
    assert "expected=" in text


def test_a05_four_taxonomies_are_navigable(site: AcceptanceSite) -> None:
    """A5: tag / category / author / month archives reach published posts."""
    result = site.build("html")
    for path in (
        "blog/tag/sphinx.html",
        "blog/category/engineering.html",
        "blog/author/alice.html",
        "blog/month/2026-08.html",
    ):
        assert result.exists(path), path
        assert result.links_are_resolvable(path), path
        page = result.html(path)
        assert page.select_one('.maatlog-post-card[data-slug="rst-post"]')
        assert page.select_one('.maatlog-post-card[data-slug="md-post"]')

    # Roles on the index resolve to those archives.
    index = result.html("index.html")
    assert "blog/tag/sphinx" in index.text or "tag/sphinx" in index.text
    post = result.html("posts/rst-post.html")
    assert post.select_one(".maatlog-sidebar")


def test_a06_global_and_taxonomy_atom(site: AcceptanceSite) -> None:
    """A6: global and taxonomy Atom feeds list only published posts with absolute URLs."""
    result = site.build("html")
    global_feed = site.atom(result, "blog/atom.xml")
    # Equal published_at → secondary sort by slug: md-post, rst-post.
    assert global_feed.slugs == ("md-post", "rst-post")
    assert global_feed.all_urls_absolute

    tag_feed = site.atom(result, "blog/tag/sphinx/atom.xml")
    assert set(tag_feed.slugs) == {"md-post", "rst-post"}
    assert tag_feed.all_urls_absolute

    for relative in (
        "blog/category/engineering/atom.xml",
        "blog/author/alice/atom.xml",
        "blog/month/2026-08/atom.xml",
    ):
        feed = site.atom(result, relative)
        assert set(feed.slugs) == {"md-post", "rst-post"}
        assert feed.all_urls_absolute


def test_a07_cross_reference_integration(site: AcceptanceSite) -> None:
    """A7: ordinary, Python, and MaatLog roles resolve across the site."""
    result = site.build("html")
    assert result.links_are_resolvable("guide.html")
    assert result.links_are_resolvable("api.html")
    assert result.links_are_resolvable("index.html")
    assert result.links_are_resolvable("posts/rst-post.html")
    guide = result.text("guide.html")
    assert "api" in guide
    assert "md-post" in guide or "posts/md-post" in guide


@pytest.mark.parametrize("builder", ["html", "dirhtml"])
def test_a08_html_and_dirhtml(site: AcceptanceSite, builder: str) -> None:
    """A8: html and dirhtml emit builder-correct posts, archives, and feeds."""
    result = site.build(builder)
    expected = site.expected_blog_outputs(builder)
    assert expected <= result.relative_files
    if builder == "html":
        assert result.links_are_resolvable("blog/tag/sphinx.html")
        assert result.links_are_resolvable("posts/rst-post.html")
    else:
        assert result.links_are_resolvable("blog/tag/sphinx/index.html")
        assert result.links_are_resolvable("posts/rst-post/index.html")


def test_a09_default_theme(site: AcceptanceSite) -> None:
    """A9: maatlog-default alone renders post chrome (sidebar + neighbors)."""
    page = site.build("html", theme="maatlog-default").html("posts/rst-post.html")
    assert page.select_one(".maatlog-sidebar")
    assert page.select_one(".maatlog-post-navigation")
    # With two published posts, neighbors should be present.
    assert page.select_one(".maatlog-nav-older") or page.select_one(".maatlog-nav-newer")
    archive = site.build("html", theme="maatlog-default").html("blog.html")
    assert archive.select_one(".maatlog-sidebar")
    assert archive.select(".maatlog-post-card")


def test_a10_third_party_theme(site: AcceptanceSite) -> None:
    """A10: registered maatlog-base child can override templates/CSS markers."""
    result = site.build("html", theme="contract_theme")
    page = result.html("posts/rst-post.html")
    assert page.select_one(".contract-theme-marker")
    assert result.exists("_static/maatlog.css")


def test_a11_theme_contract_errors(site: AcceptanceSite) -> None:
    """A11: incompatible Theme API major fails with version context."""
    error = site.build_invalid("incompatible-theme")
    text = str(error)
    assert "[maatlog.theme.api-incompatible]" in text
    assert "1.0" in text


@pytest.mark.parametrize("builder", ["text", "latex"])
def test_a12_non_html_builders(site: AcceptanceSite, builder: str) -> None:
    """A12: text/latex build posts and roles without requiring HTML feeds/CSS."""
    result = site.build(builder, theme="alabaster", warningiserror=True)
    assert result.succeeded
    assert result.relative_files_with_suffix(".xml") == frozenset()
    # Post body is processed.
    if builder == "text":
        body = result.text("posts/rst-post.txt")
        assert "Body shared with the MyST twin" in body
        index_text = result.text("index.txt")
        assert "rst-post" in index_text or "reStructuredText" in index_text
    else:
        # LaTeX source exists; no Atom artifacts.
        tex_files = [name for name in result.relative_files if name.endswith(".tex")]
        assert tex_files
