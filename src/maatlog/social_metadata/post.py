"""Post social metadata projection."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..urls import resolve_crawler_url
from .views import OpenGraphPropertyView, SocialMetadataView

if TYPE_CHECKING:
    from maatlog.views import MaatlogTemplateContext, PostView


def project_post_metadata(
    context: MaatlogTemplateContext,
    *,
    page_url: str | None,
) -> SocialMetadataView:
    post = context.post
    if post is None:
        return SocialMetadataView()
    return SocialMetadataView(
        open_graph=_open_graph(
            (
                ("og:type", "article"),
                ("og:title", _text(post.title)),
                ("og:site_name", _text(context.site.title)),
                ("og:url", _internal_url(post, page_url)),
                ("og:description", _text(post.excerpt)),
            )
        )
    )


def _text(value: str | None) -> str | None:
    """Return *value* without surrounding whitespace, or ``None`` when it carries nothing.

    ``None``, ``""`` and whitespace-only values all mean "this post does not have it",
    so they collapse to one absent case instead of emitting an empty ``content``.
    """
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _internal_url(post: PostView, page_url: str | None) -> str | None:
    """The crawler-facing URL of an internal post: explicit canonical, else the page URL.

    ``PostView.canonical_url`` is already the explicit canonical or the absolute page
    URL, so the second candidate only matters when a build resolves a page URL that the
    view layer did not. Both go through ``resolve_crawler_url`` so a relative value can
    never reach the output.
    """
    for candidate in (post.canonical_url, page_url):
        resolved = resolve_crawler_url(candidate, page_url=page_url)
        if resolved is not None:
            return resolved
    return None


def _open_graph(items: tuple[tuple[str, str | None], ...]) -> tuple[OpenGraphPropertyView, ...]:
    return tuple(
        OpenGraphPropertyView(property=name, content=content) for name, content in items if content is not None
    )
