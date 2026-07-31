from conftest import SphinxFactory

from maatlog.config import MaatlogConfig, TaxonomyAxis
from maatlog.domain import MaatlogDomain
from maatlog.taxonomy import build_domain_index


def test_domain_published_posts_returns_rebuilt_snapshot(make_sphinx: SphinxFactory) -> None:
    app = make_sphinx(
        files={
            "old.rst": _rst_post(slug="old", published_at="2026-07-01T00:00:00Z"),
            "new.rst": _rst_post(slug="new", published_at="2026-07-20T00:00:00Z"),
            "draft.rst": _rst_post(slug="draft", published_at=None),
        },
        config={"maatlog_timezone": "UTC"},
    )
    app.build()

    domain = app.env.get_domain("maatlog")
    assert isinstance(domain, MaatlogDomain)
    config = MaatlogConfig.from_sphinx(app.config)

    assert domain.published_posts() == ()
    index = domain.rebuild_index(config)

    assert [post.slug for post in domain.published_posts()] == ["new", "old"]
    assert domain.published_posts() == index.published
    assert domain.data["index"] is index
    assert index.members[TaxonomyAxis.MONTH] == {"2026-07": ("new", "old")}


def test_domain_index_matches_direct_build(make_sphinx: SphinxFactory) -> None:
    app = make_sphinx(
        files={
            "alpha.rst": _rst_post(
                slug="alpha",
                published_at="2026-07-10T00:00:00Z",
                tags="sphinx, python",
                categories="engineering",
                authors="alice",
            ),
            "beta.rst": _rst_post(
                slug="beta",
                published_at="2026-07-11T00:00:00Z",
                tags="sphinx",
                categories="news",
                authors="bob",
            ),
            "draft.rst": _rst_post(slug="draft", published_at=None, tags="hidden"),
        },
        config={"maatlog_timezone": "UTC"},
    )
    app.build()

    domain = app.env.get_domain("maatlog")
    assert isinstance(domain, MaatlogDomain)
    config = MaatlogConfig.from_sphinx(app.config)
    posts = domain.data["posts_by_docname"]

    expected = build_domain_index(posts, config)
    actual = domain.rebuild_index(config)

    assert actual == expected
    assert domain.published_posts() == expected.published
    assert "draft" not in {post.slug for post in domain.published_posts()}
    assert actual.members[TaxonomyAxis.TAG]["sphinx"] == ("beta", "alpha")


def test_rebuild_index_includes_all_slugs_including_drafts(make_sphinx: SphinxFactory) -> None:
    app = make_sphinx(
        files={
            "live.rst": _rst_post(slug="live", published_at="2026-07-01T00:00:00Z"),
            "draft.rst": _rst_post(slug="draft-slug", published_at=None),
        }
    )
    app.build()

    domain = app.env.get_domain("maatlog")
    assert isinstance(domain, MaatlogDomain)
    index = domain.rebuild_index(MaatlogConfig.from_sphinx(app.config))

    assert index.docname_by_slug == {"draft-slug": "draft", "live": "live"}


def test_clear_doc_removes_post_before_reindex(make_sphinx: SphinxFactory) -> None:
    app = make_sphinx(
        files={
            "keep.rst": _rst_post(slug="keep", published_at="2026-07-01T00:00:00Z"),
            "drop.rst": _rst_post(slug="drop", published_at="2026-07-02T00:00:00Z"),
        }
    )
    app.build()

    domain = app.env.get_domain("maatlog")
    assert isinstance(domain, MaatlogDomain)
    config = MaatlogConfig.from_sphinx(app.config)
    domain.clear_doc("drop")
    index = domain.rebuild_index(config)

    assert "drop" not in domain.data["posts_by_docname"]
    assert [post.slug for post in domain.published_posts()] == ["keep"]
    assert "drop" not in index.docname_by_slug


def _rst_post(
    *,
    slug: str,
    published_at: str | None,
    tags: str = "",
    categories: str = "",
    authors: str = "",
) -> str:
    lines = [":maatlog-post: true", f":maatlog-slug: {slug}"]
    if published_at is not None:
        lines.append(f":maatlog-published-at: {published_at}")
    if tags:
        lines.append(f":maatlog-tags: {tags}")
    if categories:
        lines.append(f":maatlog-categories: {categories}")
    if authors:
        lines.append(f":maatlog-authors: {authors}")
    title = slug.replace("-", " ").title()
    lines.extend(["", title, "=" * len(title), ""])
    return "\n".join(lines)
