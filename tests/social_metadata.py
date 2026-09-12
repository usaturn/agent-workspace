"""DOM and JSON assertions shared by social metadata tests."""

import json
from html.parser import HTMLParser
from typing import cast

from conftest import HtmlPage


class JsonLdCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.bodies: list[str] = []
        self._parts: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "script" and attributes.get("type") == "application/ld+json":
            if self._parts is not None:
                raise AssertionError("nested JSON-LD script")
            self._parts = []

    def handle_data(self, data: str) -> None:
        if self._parts is not None:
            self._parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._parts is not None:
            self.bodies.append("".join(self._parts))
            self._parts = None

    def close(self) -> None:
        super().close()
        if self._parts is not None:
            raise AssertionError("unterminated JSON-LD script")


def open_graph_values(page: HtmlPage, property_name: str) -> list[str]:
    return [item["content"] for item in page.select(f'meta[property="{property_name}"]')]


def twitter_values(page: HtmlPage, name: str) -> list[str]:
    return [item["content"] for item in page.select(f'meta[name="{name}"]')]


def json_ld_objects(page: HtmlPage) -> list[object]:
    parser = JsonLdCollector()
    parser.feed(page.text)
    parser.close()
    return [json.loads(body) for body in parser.bodies]


def assert_no_social_metadata(page: HtmlPage) -> None:
    """Fail if the page carries any OG, X Card or JSON-LD output.

    Issue #208 connects the output boundary while every projector still returns an empty
    view, so no page may carry social metadata yet. The check is a prefix check, not a
    probe of one well-known property: a projector that emitted only ``og:title`` must
    fail too. ``HtmlPage`` matches attribute values exactly (see ``_parse_selector`` in
    ``conftest``), so prefix selectors such as ``meta[property^="og:"]`` are unavailable
    and the prefixes are matched against the rendered markup instead.
    """
    assert 'property="og:' not in page.text
    assert 'name="twitter:' not in page.text
    assert json_ld_objects(page) == []


def assert_no_crawler_urls(page: HtmlPage) -> None:
    """Fail if *page* advertises a crawler-facing URL.

    Used where the build has no ``html_baseurl``. Whatever a projector emits there, it
    must not publish an absolute page, image or entity URL, because none can be
    resolved. This is the invariant every metadata lane keeps, so the assertion does not
    have to change again as #209 / #210 / #211 land. ``HtmlPage`` matches attribute
    values exactly, so the meta properties are matched against the rendered markup.
    """
    for property_name in ("og:url", "og:image"):
        assert f'property="{property_name}"' not in page.text
    assert 'name="twitter:image"' not in page.text
    for document in json_ld_objects(page):
        assert _url_keys(document) == set()


def _url_keys(value: object) -> set[str]:
    """Return the ``url`` / ``image`` keys found anywhere inside *value*."""
    found: set[str] = set()
    if isinstance(value, dict):
        for key, item in cast("dict[str, object]", value).items():
            if key in {"url", "image"}:
                found.add(key)
            found |= _url_keys(item)
    elif isinstance(value, list):
        for item in cast("list[object]", value):
            found |= _url_keys(item)
    return found
