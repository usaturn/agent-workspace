"""Unit tests for HTML metadata helpers."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from maatlog.html_metadata import format_post_date, strip_leading_document_title


@pytest.mark.parametrize(
    ("body_html", "expected"),
    [
        (
            '<section id="hello"><h1>Title<a class="headerlink" href="#hello">¶</a></h1><p>Body</p></section>',
            '<section id="hello"><p>Body</p></section>',
        ),
        ("<p>No heading here.</p>", "<p>No heading here.</p>"),
    ],
)
def test_strip_leading_document_title_removes_only_first_h1(body_html: str, expected: str) -> None:
    assert strip_leading_document_title(body_html) == expected


def test_strip_leading_document_title_leaves_later_headings() -> None:
    body_html = "<h1>Title</h1><h1>Another</h1><p>Body</p>"
    assert strip_leading_document_title(body_html) == "<h1>Another</h1><p>Body</p>"


def test_format_post_date_uses_site_timezone() -> None:
    published_at = datetime(2025, 6, 28, 0, 0, tzinfo=ZoneInfo("Asia/Tokyo"))
    assert format_post_date(published_at, ZoneInfo("Asia/Tokyo")) == "2025年6月28日"


def test_format_post_date_shifts_calendar_day_across_timezones() -> None:
    published_at = datetime(2025, 6, 28, 0, 0, tzinfo=ZoneInfo("Asia/Tokyo"))
    assert format_post_date(published_at, ZoneInfo("UTC")) == "2025年6月27日"
