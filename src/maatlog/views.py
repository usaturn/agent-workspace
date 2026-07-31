"""Stable, template-facing view models for the MaatLog Theme API 1.0 context."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Literal, Self

from jinja2 import TemplateNotFound
from sphinx.application import Sphinx
from sphinx.builders import Builder

from .model import Post

PageKind = Literal["normal", "post", "archive"]


@dataclass(frozen=True, slots=True)
class FeedLinkView:
    title: str
    url: str


@dataclass(frozen=True, slots=True)
class TaxonomyItemView:
    id: str
    label: str
    count: int
    url: str


@dataclass(frozen=True, slots=True)
class TaxonomyNavigationView:
    tags: tuple[TaxonomyItemView, ...]
    categories: tuple[TaxonomyItemView, ...]
    authors: tuple[TaxonomyItemView, ...]
    months: tuple[TaxonomyItemView, ...]

    @classmethod
    def empty(cls) -> Self:
        return cls((), (), (), ())


@dataclass(frozen=True, slots=True)
class PostCardView:
    title: str
    page_url: str
    published_at: datetime | None
    excerpt: str | None
    image_url: str | None
    tags: tuple[str, ...]
    categories: tuple[str, ...]
    authors: tuple[str, ...]
    external_url: str | None


@dataclass(frozen=True, slots=True)
class PostView:
    title: str
    slug: str
    docname: str
    page_url: str
    canonical_url: str | None
    external_url: str | None
    published_at: datetime | None
    expires_at: datetime | None
    excerpt: str | None
    image_url: str | None
    tags: tuple[str, ...]
    categories: tuple[str, ...]
    authors: tuple[str, ...]
    body_html: str | None


@dataclass(frozen=True, slots=True)
class ArchiveView:
    kind: str
    id: str | None
    label: str
    docname: str
    page_number: int
    total_posts: int


@dataclass(frozen=True, slots=True)
class PaginationView:
    current: int
    total_pages: int
    previous_url: str | None
    next_url: str | None
    pages: tuple[tuple[int, str], ...]


@dataclass(frozen=True, slots=True)
class NavigationView:
    newer_post: PostCardView | None
    older_post: PostCardView | None


@dataclass(frozen=True, slots=True)
class MaatlogTemplateContext:
    api_version: str = "1.0"
    page_kind: PageKind = "normal"
    post: PostView | None = None
    posts: tuple[PostCardView, ...] = ()
    archive: ArchiveView | None = None
    pagination: PaginationView | None = None
    navigation: NavigationView = NavigationView(None, None)
    feeds: tuple[FeedLinkView, ...] = ()
    taxonomies: TaxonomyNavigationView = TaxonomyNavigationView.empty()


def empty_context() -> MaatlogTemplateContext:
    """Return a fully-keyed normal-page context with empty / None values."""
    return MaatlogTemplateContext()


def as_template_mapping(context: MaatlogTemplateContext) -> dict[str, Any]:
    """Convert *context* to a plain mapping for Jinja (stable public keys)."""
    return asdict(context)


def post_card_view(
    post: Post,
    *,
    page_url: str = "",
    image_url: str | None = None,
) -> PostCardView:
    """Project a domain :class:`Post` into a list/card view."""
    return PostCardView(
        title=post.title,
        page_url=page_url,
        published_at=post.published_at,
        excerpt=post.excerpt,
        image_url=_resolve_image_url(post, image_url),
        tags=post.tags,
        categories=post.categories,
        authors=post.authors,
        external_url=post.external_url,
    )


def post_view(
    post: Post,
    *,
    body_html: str | None = None,
    page_url: str = "",
    image_url: str | None = None,
) -> PostView:
    """Project a domain :class:`Post` into a full post page view.

    External posts never expose ``body_html``; callers may still pass a body
    fragment, but it is discarded when ``post.external_url`` is set.
    """
    resolved_body = None if post.external_url is not None else body_html
    canonical = post.canonical_url if post.canonical_url is not None else page_url or None
    return PostView(
        title=post.title,
        slug=post.slug,
        docname=post.docname,
        page_url=page_url,
        canonical_url=canonical,
        external_url=post.external_url,
        published_at=post.published_at,
        expires_at=post.expires_at,
        excerpt=post.excerpt,
        image_url=_resolve_image_url(post, image_url),
        tags=post.tags,
        categories=post.categories,
        authors=post.authors,
        body_html=resolved_body,
    )


def build_post_context(
    post: Post,
    *,
    body_html: str | None = None,
    page_url: str = "",
    image_url: str | None = None,
    navigation: NavigationView | None = None,
    feeds: tuple[FeedLinkView, ...] = (),
    taxonomies: TaxonomyNavigationView | None = None,
) -> MaatlogTemplateContext:
    """Build a ``page_kind="post"`` template context for *post*."""
    return MaatlogTemplateContext(
        page_kind="post",
        post=post_view(
            post,
            body_html=body_html,
            page_url=page_url,
            image_url=image_url,
        ),
        navigation=navigation if navigation is not None else NavigationView(None, None),
        feeds=feeds,
        taxonomies=taxonomies if taxonomies is not None else TaxonomyNavigationView.empty(),
    )


def theme_can_resolve_template(app: Sphinx, name: str) -> bool:
    """Return True when the active HTML theme loader can load *name*."""
    templates = getattr(app.builder, "templates", None)
    if templates is None:
        return False
    environment = getattr(templates, "environment", None)
    if environment is None:
        return False
    try:
        environment.get_template(name)
    except TemplateNotFound:
        return False
    return True


def page_url_for(builder: Builder, docname: str) -> str:
    """Return the builder URI for *docname*, or empty string if unavailable."""
    try:
        return builder.get_target_uri(docname)
    except Exception:  # noqa: BLE001 — builders may raise for unknown docs
        return ""


def _resolve_image_url(post: Post, image_url: str | None) -> str | None:
    if image_url is not None:
        return image_url
    return post.image_uri
