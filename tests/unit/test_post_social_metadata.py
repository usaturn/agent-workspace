from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from maatlog.social_metadata import SocialMetadataView, project_social_metadata
from maatlog.social_metadata.post import project_post_metadata
from maatlog.views import (
    MaatlogTemplateContext,
    PostTaxonomiesView,
    PostView,
    SiteView,
)

PAGE_URL = "https://example.test/docs/posts/hello.html"


def make_post(**overrides: Any) -> PostView:
    """A minimal internal post; every field a test cares about is overridable."""
    fields: dict[str, Any] = {
        "title": "Hello World",
        "slug": "hello",
        "docname": "posts/hello",
        "page_url": PAGE_URL,
        "canonical_url": PAGE_URL,
        "external_url": None,
        "published_at": datetime(2026, 9, 1, 12, 0, tzinfo=UTC),
        "expires_at": None,
        "excerpt": "An excerpt.",
        "image_url": None,
        "tags": (),
        "categories": (),
        "authors": (),
        "body_html": "<p>Body</p>",
        "top_image_url": None,
        "top_image_alt": "",
        "taxonomies": PostTaxonomiesView.empty(),
    }
    fields.update(overrides)
    return PostView(**fields)


def make_context(post: PostView, **overrides: Any) -> MaatlogTemplateContext:
    fields: dict[str, Any] = {
        "page_kind": "post",
        "post": post,
        "site": SiteView(title="Example Blog", tagline="Tagline", archive_url="blog.html"),
    }
    fields.update(overrides)
    return MaatlogTemplateContext(**fields)


def open_graph(view: SocialMetadataView) -> list[tuple[str, str]]:
    return [(item.property, item.content) for item in view.open_graph]


def test_internal_post_emits_basic_open_graph() -> None:
    view = project_post_metadata(make_context(make_post()), page_url=PAGE_URL)

    assert open_graph(view) == [
        ("og:type", "article"),
        ("og:title", "Hello World"),
        ("og:site_name", "Example Blog"),
        ("og:url", PAGE_URL),
        ("og:description", "An excerpt."),
    ]


def test_explicit_canonical_wins_over_page_url() -> None:
    post = make_post(canonical_url="https://example.test/elsewhere.html?utm=1#top")
    view = project_post_metadata(make_context(post), page_url=PAGE_URL)

    assert ("og:url", "https://example.test/elsewhere.html?utm=1#top") in open_graph(view)


def test_missing_values_are_omitted_not_emptied() -> None:
    post = make_post(canonical_url=None, excerpt="   ")
    context = make_context(post, site=SiteView(title="", tagline=None, archive_url="blog.html"))
    view = project_post_metadata(context, page_url=None)

    assert open_graph(view) == [("og:type", "article"), ("og:title", "Hello World")]


def test_post_page_without_post_view_is_empty() -> None:
    view = project_post_metadata(MaatlogTemplateContext(page_kind="post"), page_url=PAGE_URL)

    assert view.open_graph == ()
    assert view.twitter == ()
    assert view.json_ld is None


def test_dispatcher_reaches_the_post_projector() -> None:
    view = project_social_metadata(make_context(make_post()), page_url=PAGE_URL)

    assert ("og:type", "article") in open_graph(view)
