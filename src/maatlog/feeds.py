"""Immutable Atom feed projection and deterministic XML serialization."""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from importlib.metadata import version as package_version
from xml.etree.ElementTree import Element, SubElement, register_namespace, tostring

from .model import Post
from .urls import PostUrls, absolutize_fragment_urls

ATOM = "http://www.w3.org/2005/Atom"
_PACKAGE_VERSION = package_version("maatlog")
DEFAULT_GENERATOR = f"MaatLog {_PACKAGE_VERSION}"

_LINK_SELF = ("self", "application/atom+xml")
_LINK_ALTERNATE_HTML = ("alternate", "text/html")


@dataclass(frozen=True, slots=True)
class AtomCategory:
    term: str
    label: str
    scheme: str


@dataclass(frozen=True, slots=True)
class AtomEntry:
    identifier: str
    title: str
    published: datetime
    alternate_url: str
    related_url: str | None
    authors: tuple[str, ...]
    categories: tuple[AtomCategory, ...]
    summary: str | None
    content_html: str


@dataclass(frozen=True, slots=True)
class AtomFeed:
    identifier: str
    title: str
    updated: datetime
    self_url: str
    alternate_url: str
    author: str
    generator: str
    entries: tuple[AtomEntry, ...]


def feed_title(project_title: str, taxonomy_label: str | None = None) -> str:
    """Build a feed title; taxonomy feeds append `` — label``."""
    if taxonomy_label is None:
        return project_title
    return f"{project_title} — {taxonomy_label}"


def feed_author(project_author: str | None, project_title: str) -> str:
    """Resolve feed-level author: Sphinx ``author`` if non-empty, else project title."""
    if isinstance(project_author, str) and project_author.strip():
        return project_author.strip()
    return project_title


def default_generator() -> str:
    """Return ``MaatLog <version>`` for the Atom generator element."""
    return DEFAULT_GENERATOR


def atom_categories(
    tags: Sequence[str],
    categories: Sequence[str],
    *,
    tag_labels: Mapping[str, str] | None = None,
    category_labels: Mapping[str, str] | None = None,
) -> tuple[AtomCategory, ...]:
    """Project tag／category IDs into Atom categories (tags first, then categories)."""
    result: list[AtomCategory] = []
    tag_map = tag_labels or {}
    category_map = category_labels or {}
    for term in tags:
        result.append(
            AtomCategory(
                term=term,
                label=tag_map.get(term, term),
                scheme="urn:maatlog:tag",
            )
        )
    for term in categories:
        result.append(
            AtomCategory(
                term=term,
                label=category_map.get(term, term),
                scheme="urn:maatlog:category",
            )
        )
    return tuple(result)


def atom_entry(
    post: Post,
    *,
    urls: PostUrls,
    body_html: str | None = None,
    tag_labels: Mapping[str, str] | None = None,
    category_labels: Mapping[str, str] | None = None,
    author_labels: Mapping[str, str] | None = None,
) -> AtomEntry:
    """Project a published post into an :class:`AtomEntry`.

    External posts use excerpt HTML as content and set ``related_url`` to the
    MaatLog page URL; source ``body_html`` is never used. Internal posts use the
    provided body fragment with relative ``href``／``src`` absolutized against
    ``urls.page_url``.

    Taxonomy IDs in *post.authors* are mapped to display names via
    *author_labels* (defaulting to the ID when missing), matching tag／category
    label handling.
    """
    if post.published_at is None:
        msg = "atom entries require a published_at datetime"
        raise ValueError(msg)

    is_external = urls.external_url is not None
    if is_external:
        content_html = _excerpt_as_html(post.excerpt)
        related_url: str | None = urls.page_url
    else:
        raw = body_html or ""
        content_html = absolutize_fragment_urls(raw, urls.page_url) if raw else ""
        related_url = None

    author_map = author_labels or {}
    authors = tuple(author_map.get(author_id, author_id) for author_id in post.authors)

    return AtomEntry(
        identifier=urls.canonical_url,
        title=post.title,
        published=post.published_at,
        alternate_url=urls.primary_url,
        related_url=related_url,
        authors=authors,
        categories=atom_categories(
            post.tags,
            post.categories,
            tag_labels=tag_labels,
            category_labels=category_labels,
        ),
        summary=post.excerpt,
        content_html=content_html,
    )


def atom_feed(
    *,
    identifier: str,
    title: str,
    self_url: str,
    alternate_url: str,
    author: str,
    entries: Sequence[AtomEntry] = (),
    build_time: datetime,
    generator: str | None = None,
    limit: int | None = None,
) -> AtomFeed:
    """Build an :class:`AtomFeed` from ordered entries.

    *entries* must already be in published sequence order. *limit* truncates
    that sequence (``maatlog_feed_limit``). *updated* is the newest remaining
    entry's ``published``, or *build_time* when empty.
    """
    selected = tuple(entries)
    if limit is not None:
        selected = selected[:limit]
    if selected:
        updated = max(entry.published for entry in selected)
    else:
        updated = build_time
    return AtomFeed(
        identifier=identifier,
        title=title,
        updated=updated,
        self_url=self_url,
        alternate_url=alternate_url,
        author=author,
        generator=generator if generator is not None else default_generator(),
        entries=selected,
    )


def serialize_atom(feed: AtomFeed) -> bytes:
    """Serialize *feed* to UTF-8 Atom XML with a declaration.

    Attribute and child element order are fixed for byte-identical output given
    the same input values. Datetimes keep their original offset (RFC 3339);
    microseconds appear only when non-zero on the input value.
    """
    register_namespace("", ATOM)
    root = Element(_tag("feed"))

    _text_child(root, "id", feed.identifier)
    _text_child(root, "title", feed.title)
    _text_child(root, "updated", _rfc3339(feed.updated))
    _link(root, href=feed.self_url, rel=_LINK_SELF[0], type_=_LINK_SELF[1])
    _link(root, href=feed.alternate_url, rel=_LINK_ALTERNATE_HTML[0], type_=_LINK_ALTERNATE_HTML[1])
    _text_child(root, "generator", feed.generator)
    author_el = SubElement(root, _tag("author"))
    _text_child(author_el, "name", feed.author)

    for entry in feed.entries:
        entry_el = SubElement(root, _tag("entry"))
        _text_child(entry_el, "id", entry.identifier)
        _text_child(entry_el, "title", entry.title)
        _text_child(entry_el, "published", _rfc3339(entry.published))
        _text_child(entry_el, "updated", _rfc3339(entry.published))
        _link(entry_el, href=entry.alternate_url, rel="alternate")
        if entry.related_url is not None:
            _link(entry_el, href=entry.related_url, rel="related")
        for name in entry.authors:
            author_el = SubElement(entry_el, _tag("author"))
            _text_child(author_el, "name", name)
        for category in entry.categories:
            cat_el = SubElement(entry_el, _tag("category"))
            # Fixed attribute insertion order: term, label, scheme.
            cat_el.set("term", category.term)
            cat_el.set("label", category.label)
            cat_el.set("scheme", category.scheme)
        if entry.summary is not None:
            summary_el = SubElement(entry_el, _tag("summary"))
            summary_el.set("type", "text")
            summary_el.text = entry.summary
        content_el = SubElement(entry_el, _tag("content"))
        content_el.set("type", "html")
        content_el.text = entry.content_html

    return tostring(root, encoding="utf-8", xml_declaration=True)


def _tag(local: str) -> str:
    return f"{{{ATOM}}}{local}"


def _text_child(parent: Element, local: str, text: str) -> Element:
    element = SubElement(parent, _tag(local))
    element.text = text
    return element


def _link(
    parent: Element,
    *,
    href: str,
    rel: str,
    type_: str | None = None,
) -> Element:
    element = SubElement(parent, _tag("link"))
    # Fixed attribute insertion order: href, rel, type.
    element.set("href", href)
    element.set("rel", rel)
    if type_ is not None:
        element.set("type", type_)
    return element


def _rfc3339(value: datetime) -> str:
    """Format *value* as RFC 3339 without forcing UTC or dropping offset."""
    if value.tzinfo is None:
        msg = "Atom datetimes must be timezone-aware"
        raise ValueError(msg)
    return value.isoformat()


def _excerpt_as_html(excerpt: str | None) -> str:
    """Wrap excerpt text in a single HTML paragraph (escaped once for HTML)."""
    if not excerpt:
        return ""
    return f"<p>{html.escape(excerpt, quote=False)}</p>"
