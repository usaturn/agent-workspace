"""Integration coverage for post social metadata in the rendered HTML (issue #209)."""

from __future__ import annotations

from typing import cast

import pytest
from conftest import HtmlPage, ProjectFactory
from social_metadata import json_ld_objects, open_graph_values, twitter_values

POST_FILES: dict[str, str | bytes] = {
    "index.rst": "Home\n====\n",
    "posts/internal.rst": (
        ":maatlog-post: true\n:maatlog-slug: internal\n:maatlog-published-at: 2026-09-01T12:00:00Z\n"
        ":maatlog-excerpt: An internal excerpt.\n:maatlog-tags: sphinx, python\n"
        ":maatlog-categories: engineering\n:maatlog-authors: alice, bob\n\n"
        "Internal Post\n=============\n\nBody.\n"
    ),
    "posts/external.rst": (
        ":maatlog-post: true\n:maatlog-slug: external\n:maatlog-published-at: 2026-09-02T12:00:00Z\n"
        ":maatlog-excerpt: An external excerpt.\n"
        ":maatlog-external-url: https://elsewhere.test/articles/hello\n\n"
        "External Post\n=============\n"
    ),
    "authors/alice.md": "# Alice\n",
}

POST_CONFIG = {
    "html_baseurl": "https://example.test/docs/",
    "maatlog_home_docname": "index",
    "maatlog_authors": {"alice": "Alice Anderson", "bob": "Bob Brown"},
    "maatlog_author_profiles": {"alice": {"about_docname": "authors/alice"}},
}

#: Image-bearing posts on top of the shared ``POST_FILES`` tree.
IMAGE_FILES: dict[str, str | bytes] = {
    **POST_FILES,
    "posts/with-image.rst": (
        ":maatlog-post: true\n:maatlog-slug: with-image\n:maatlog-published-at: 2026-09-03T12:00:00Z\n"
        ":maatlog-excerpt: An image excerpt.\n"
        ":maatlog-image: images/cover.png\n\n"
        "Image Post\n==========\n\nBody.\n"
    ),
    "posts/maattop.rst": (
        ":maatlog-post: true\n:maatlog-slug: maattop\n:maatlog-published-at: 2026-09-04T12:00:00Z\n"
        ":maatlog-excerpt: A maattop excerpt.\n\n"
        "Maattop Post\n============\n\n"
        ".. maatlog:maattop:: images/hero.png\n"
        "   :alt: A beautiful landscape\n\nBody.\n"
    ),
    "posts/images/cover.png": b"png-bytes",
    "posts/images/hero.png": b"png-bytes",
}

#: Values that must stay inside the JSON-LD ``<script>`` rather than breaking out of it.
#: U+2028/U+2029 escaping is covered at the unit level (test_json_ld_serialization);
#: docutils normalises a literal U+2028 in RST headings and field bodies to a line break,
#: so it cannot be threaded through an RST source and is left out here.
HOSTILE_TITLE = "</script><script>alert(x)</script> & <>"
HOSTILE_EXCERPT = "an <excerpt> with </script> & <tag> values"


@pytest.mark.parametrize(("builder", "suffix"), [("html", ".html"), ("dirhtml", "/index.html")])
def test_internal_post_head_carries_one_of_each_property(
    make_project: ProjectFactory, builder: str, suffix: str
) -> None:
    result = make_project(
        files=POST_FILES, config=POST_CONFIG, builder=builder, source_date_epoch="1789171200"
    ).build()
    page = result.html(f"posts/internal{suffix}")

    assert open_graph_values(page, "og:type") == ["article"]
    assert open_graph_values(page, "og:title") == ["Internal Post"]
    assert open_graph_values(page, "og:description") == ["An internal excerpt."]
    assert open_graph_values(page, "article:tag") == ["sphinx", "python"]
    assert open_graph_values(page, "article:section") == ["engineering"]
    assert open_graph_values(page, "article:published_time") == ["2026-09-01T12:00:00+00:00"]
    assert twitter_values(page, "twitter:card") == ["summary"]
    assert twitter_values(page, "twitter:title") == ["Internal Post"]
    url = open_graph_values(page, "og:url")
    assert url == ["https://example.test/docs/posts/internal" + (".html" if builder == "html" else "/")]

    documents = json_ld_objects(page)
    assert len(documents) == 1
    document = documents[0]
    assert isinstance(document, dict)
    assert document["@type"] == "BlogPosting"
    assert document["headline"] == "Internal Post"
    assert document["url"] == url[0]
    assert document["keywords"] == ["sphinx", "python"]
    authors = cast(list[dict[str, object]], document["author"])
    assert [person["name"] for person in authors] == ["Alice Anderson", "Bob Brown"]
    alice_profile = "https://example.test/docs/blog/author/alice" + (".html" if builder == "html" else "/")
    assert authors[0]["url"] == alice_profile


def test_explicit_canonical_drives_the_shared_url(make_project: ProjectFactory) -> None:
    files = dict(POST_FILES)
    source = files["posts/internal.rst"]
    assert isinstance(source, str)
    files["posts/internal.rst"] = source.replace(
        ":maatlog-slug: internal\n",
        ":maatlog-slug: internal\n:maatlog-canonical-url: https://example.test/canonical.html?utm=1\n",
    )
    result = make_project(files=files, config=POST_CONFIG, source_date_epoch="1789171200").build()
    page = result.html("posts/internal.html")

    assert open_graph_values(page, "og:url") == ["https://example.test/canonical.html?utm=1"]
    assert page.select('link[rel="canonical"]') == [
        {"rel": "canonical", "href": "https://example.test/canonical.html?utm=1"}
    ]


def test_external_post_is_not_presented_as_a_blog_posting(make_project: ProjectFactory) -> None:
    result = make_project(files=POST_FILES, config=POST_CONFIG, source_date_epoch="1789171200").build()
    page = result.html("posts/external.html")

    assert open_graph_values(page, "og:type") == ["website"]
    assert open_graph_values(page, "og:url") == ["https://elsewhere.test/articles/hello"]
    assert open_graph_values(page, "article:published_time") == []
    assert json_ld_objects(page) == []
    assert page.select('link[rel="canonical"]') == [
        {"rel": "canonical", "href": "https://example.test/docs/posts/external.html"}
    ]


def test_missing_baseurl_degrades_without_breaking_the_build(make_project: ProjectFactory) -> None:
    result = make_project(
        files=POST_FILES,
        config={**POST_CONFIG, "html_baseurl": "", "maatlog_generate_feeds": False},
        source_date_epoch="1789171200",
    ).build()
    page = result.html("posts/internal.html")

    assert open_graph_values(page, "og:type") == ["article"]
    assert open_graph_values(page, "og:title") == ["Internal Post"]
    assert open_graph_values(page, "og:url") == []
    assert open_graph_values(page, "og:image") == []
    assert "html_baseurl" not in result.warnings
    documents = json_ld_objects(page)
    assert len(documents) == 1
    assert isinstance(documents[0], dict)
    assert "url" not in documents[0]


def test_incremental_and_parallel_builds_do_not_duplicate_metadata(make_project: ProjectFactory) -> None:
    project = make_project(files=POST_FILES, config=POST_CONFIG, source_date_epoch="1789171200")
    first = project.build().html("posts/internal.html")
    source = POST_FILES["posts/internal.rst"]
    assert isinstance(source, str)
    project.write("posts/internal.rst", source.replace("Internal Post\n=============", "Renamed\n======="))
    second = project.build(reuse_environment=True).html("posts/internal.html")

    assert open_graph_values(second, "og:title") == ["Renamed"]
    assert len(json_ld_objects(second)) == 1

    parallel = (
        make_project(files=POST_FILES, config=POST_CONFIG, source_date_epoch="1789171200")
        .build(parallel=4)
        .html("posts/internal.html")
    )
    assert open_graph_values(parallel, "og:type") == open_graph_values(first, "og:type")
    assert len(json_ld_objects(parallel)) == 1


def test_representative_image_is_absolutized_and_maattop_supplies_alt(
    make_project: ProjectFactory,
) -> None:
    result = make_project(files=IMAGE_FILES, config=POST_CONFIG, source_date_epoch="1789171200").build()

    def shared_image(page: HtmlPage, *, alt: list[str]) -> None:
        og_image = open_graph_values(page, "og:image")
        assert len(og_image) == 1
        assert og_image[0].endswith(".png")
        assert og_image[0].startswith("https://example.test/docs/")
        assert "_images/" in og_image[0]
        assert open_graph_values(page, "og:image:alt") == alt
        assert twitter_values(page, "twitter:card") == ["summary_large_image"]

    # A representative image is shared absolutely, without an alt; maattop supplies its :alt:.
    shared_image(result.html("posts/with-image.html"), alt=[])
    shared_image(result.html("posts/maattop.html"), alt=["A beautiful landscape"])


def test_hostile_values_cannot_escape_the_json_ld_script(make_project: ProjectFactory) -> None:
    files = dict(POST_FILES)
    files["posts/internal.rst"] = (
        ":maatlog-post: true\n:maatlog-slug: internal\n:maatlog-published-at: 2026-09-01T12:00:00Z\n"
        f":maatlog-excerpt: {HOSTILE_EXCERPT}\n:maatlog-tags: sphinx, python\n"
        ":maatlog-categories: engineering\n:maatlog-authors: alice, bob\n\n"
        f"{HOSTILE_TITLE}\n"
        f"{'=' * len(HOSTILE_TITLE)}\n\nBody.\n"
    )
    result = make_project(files=files, config=POST_CONFIG, source_date_epoch="1789171200").build()
    page = result.html("posts/internal.html")

    documents = json_ld_objects(page)
    assert len(documents) == 1
    assert isinstance(documents[0], dict)
    assert documents[0]["headline"] == HOSTILE_TITLE
    assert documents[0]["description"] == HOSTILE_EXCERPT
