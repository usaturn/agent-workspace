"""DOM and JSON assertions shared by social metadata tests."""

import json
from html.parser import HTMLParser

from tests.conftest import HtmlPage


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
    assert page.select('meta[property="og:type"]') == []
    assert page.select('meta[name="twitter:card"]') == []
    assert json_ld_objects(page) == []
