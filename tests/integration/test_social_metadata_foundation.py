from __future__ import annotations

import pytest
from conftest import ProjectFactory

import maatlog.extension as extension
from maatlog.social_metadata import SocialMetadataView
from maatlog.views import MaatlogTemplateContext, PageKind

FOUNDATION_FILES: dict[str, str | bytes] = {
    "index.rst": "Home\n====\n",
    "post.rst": (
        ":maatlog-post: true\n:maatlog-slug: post\n:maatlog-published-at: 2026-09-01T00:00:00Z\n"
        ":maatlog-tags: sphinx\n:maatlog-categories: engineering\n:maatlog-authors: alice\n\nPost\n====\n"
    ),
    "authors/alice.md": "# Alice\n",
}

FOUNDATION_CONFIG = {
    "html_baseurl": "https://example.test/docs/",
    "maatlog_home_docname": "index",
    "maatlog_authors": {"alice": "Alice"},
    "maatlog_author_profiles": {"alice": {"about_docname": "authors/alice"}},
}


@pytest.mark.parametrize("builder", ["html", "dirhtml"])
def test_full_html_projects_every_page_kind(
    make_project: ProjectFactory, monkeypatch: pytest.MonkeyPatch, builder: str
) -> None:
    calls: list[tuple[PageKind, str | None]] = []

    def projector(context: MaatlogTemplateContext, *, page_url: str | None) -> SocialMetadataView:
        calls.append((context.page_kind, page_url))
        return SocialMetadataView()

    monkeypatch.setattr(extension, "project_social_metadata", projector, raising=False)
    result = make_project(
        files=FOUNDATION_FILES,
        config=FOUNDATION_CONFIG,
        builder=builder,
        source_date_epoch="1789171200",
    ).build()
    assert result.path("index.html").is_file()
    assert {kind for kind, _ in calls} >= {"home", "post", "profile", "archive", "normal"}
    assert all(url is not None and url.startswith("https://example.test/docs/") for _, url in calls)


@pytest.mark.parametrize("builder", ["text", "singlehtml"])
def test_non_full_html_skips_metadata_without_baseurl(
    make_project: ProjectFactory, monkeypatch: pytest.MonkeyPatch, builder: str
) -> None:
    def fail(context: MaatlogTemplateContext, *, page_url: str | None) -> SocialMetadataView:
        raise AssertionError("metadata projector must not run")

    monkeypatch.setattr(extension, "project_social_metadata", fail, raising=False)
    result = make_project(
        files=FOUNDATION_FILES,
        config={**FOUNDATION_CONFIG, "html_baseurl": ""},
        builder=builder,
        source_date_epoch="1789171200",
    ).build()
    assert result.path("index.txt" if builder == "text" else "index.html").is_file()
    assert "html_baseurl" not in result.warnings
