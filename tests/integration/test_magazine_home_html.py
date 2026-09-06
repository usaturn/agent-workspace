"""Magazine Home markup (Issue #179). Component tests render maatlog-base Jinja directly."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path

from bs4 import BeautifulSoup, Tag
from jinja2 import FileSystemLoader
from jinja2.sandbox import SandboxedEnvironment

import maatlog
from conftest import ProjectFactory
from maatlog.extension import maatlog_json
from maatlog.views import PostCardView, PostTaxonomiesView, TaxonomyLinkView

BASE_THEME = Path(maatlog.__file__).parent / "themes" / "maatlog-base"
PUBLISHED = datetime(2026, 7, 31, 9, 0, tzinfo=timezone.utc)


def _env() -> SandboxedEnvironment:
    environment = SandboxedEnvironment(loader=FileSystemLoader(str(BASE_THEME)))
    environment.filters["maatlog_json"] = maatlog_json
    return environment


def render_template(name: str, **kwargs: object) -> BeautifulSoup:
    html = _env().get_template(name).render(**kwargs)
    return BeautifulSoup(html, "html.parser")


def render_card(**kwargs: object) -> BeautifulSoup:
    return render_template("maatlog/components/post-card.html", **kwargs)


def render_grid(**kwargs: object) -> BeautifulSoup:
    return render_template("maatlog/components/post-grid.html", **kwargs)


def make_card(
    slug: str,
    *,
    title: str | None = None,
    image_url: str | None = None,
    excerpt: str | None = "Excerpt",
    category: str | None = "engineering",
    tag: str | None = "sphinx",
    author: str | None = "alice",
) -> PostCardView:
    def links(kind: str, value: str | None) -> tuple[TaxonomyLinkView, ...]:
        if not value:
            return ()
        return (TaxonomyLinkView(id=value, label=value, url=f"blog/{kind}/{value}.html"),)

    return PostCardView(
        title=title or slug,
        page_url=f"{slug}.html",
        published_at=PUBLISHED,
        excerpt=excerpt,
        image_url=image_url,
        tags=(tag,) if tag else (),
        categories=(category,) if category else (),
        authors=(author,) if author else (),
        external_url=None,
        slug=slug,
        taxonomies=PostTaxonomiesView(
            tags=links("tag", tag),
            categories=links("category", category),
            authors=links("author", author),
        ),
    )


def _direct_child_classes(article: Tag) -> list[str]:
    classes: list[str] = []
    for child in article.children:
        if not isinstance(child, Tag):
            continue
        class_list = child.get("class")
        if isinstance(class_list, list) and class_list:
            classes.append(str(class_list[0]))
        else:
            classes.append(child.name or "")
    return classes


def test_lead_card_exposes_variant_classes_and_home_order() -> None:
    card = make_card("lead", image_url="hero.png")
    soup = render_card(card=card, card_variant="lead", card_anchor=card.slug)
    article = soup.select_one("article")
    assert article is not None
    class_names = article.get("class")
    assert class_names is not None
    assert "maatlog-post-card" in class_names
    assert "maatlog-post-card-featured" in class_names
    assert "maatlog-post-card-lead" in class_names
    assert article["data-maatlog-card-variant"] == "lead"
    assert article["id"] == "maatlog-post-lead"
    assert _direct_child_classes(article) == [
        "maatlog-post-card-image",
        "maatlog-post-card-eyebrow",
        "maatlog-post-card-title",
        "maatlog-post-card-excerpt",
        "maatlog-post-card-meta",
        "maatlog-post-card-authors",
    ]
    assert article.select_one(".maatlog-post-card-eyebrow .maatlog-post-card-categories") is not None
    assert article.select_one("img.maatlog-post-card-image")["alt"] == ""
    assert article.select_one("h1") is None
    title_links = article.select("h2.maatlog-post-card-title a")
    assert len(title_links) == 1
    assert article.select_one("a.maatlog-taxonomy-link") is not None
    assert article.parent is not None
    assert soup.select_one("a > article") is None


def test_secondary_and_latest_variants_do_not_reuse_the_old_featured_only_class_set() -> None:
    secondary = render_card(card=make_card("two"), card_variant="secondary").select_one("article")
    latest = render_card(card=make_card("three"), card_variant="latest").select_one("article")
    assert secondary is not None and latest is not None
    assert "maatlog-post-card-secondary" in secondary["class"]
    assert "maatlog-post-card-featured" in secondary["class"]
    assert secondary["data-maatlog-card-variant"] == "secondary"
    assert "maatlog-post-card-featured" not in latest["class"]
    assert "maatlog-post-card-lead" not in latest["class"]
    assert latest["data-maatlog-card-variant"] == "latest"


def test_legacy_featured_variant_keeps_the_archive_internal_order() -> None:
    card = make_card("old", image_url="card.png")
    article = render_card(card=card, card_variant="featured").select_one("article")
    assert article is not None
    assert article["class"] == ["maatlog-post-card", "maatlog-post-card-featured"]
    assert article["data-maatlog-card-variant"] == "featured"
    assert _direct_child_classes(article) == [
        "maatlog-post-card-image",
        "maatlog-post-card-title",
        "maatlog-post-card-date",
        "maatlog-post-card-excerpt",
        "maatlog-post-card-meta",
    ]
    assert article.select_one(".maatlog-post-card-eyebrow") is None
    assert article.select_one(".maatlog-post-card-meta .maatlog-post-card-categories") is not None


def test_home_card_omits_image_and_excerpt_instead_of_placeholders() -> None:
    card = make_card("plain", image_url=None, excerpt=None, category=None, tag=None, author=None)
    article = render_card(card=card, card_variant="lead").select_one("article")
    assert article is not None
    assert article.select_one("img") is None
    assert "placeholder" not in str(article).lower()
    assert article.select_one(".maatlog-post-card-excerpt") is None
    assert article.select_one(".maatlog-post-card-eyebrow") is None


def test_home_card_escapes_untrusted_title_and_slug() -> None:
    card = make_card('"><script>x</script>', title='Title<script>x</script>')
    html = str(render_card(card=card, card_variant="latest", card_anchor=card.slug))
    assert "<script>" not in html
    assert "Title&lt;script&gt;x&lt;/script&gt;" in html
