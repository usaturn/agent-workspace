import os
from collections.abc import Collection, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from docutils import nodes
from sphinx.application import Sphinx
from sphinx.config import Config
from sphinx.environment import BuildEnvironment
from sphinx.util.typing import ExtensionMetadata

from .archives import project_archives
from .clock import resolve_build_time
from .config import MaatlogConfig, register_config
from .domain import MaatlogDomain
from .metadata import capture_source, cleanup_sources, collect_post
from .model import Post
from .taxonomy import DomainIndex
from .theme_api import validate_selected_theme
from .views import (
    archive_context,
    as_template_mapping,
    build_post_context,
    empty_context,
    page_url_for,
    theme_can_resolve_template,
)

POST_TEMPLATE = "maatlog/post.html"
ARCHIVE_TEMPLATE = "maatlog/archive.html"
_THEMES_DIR = Path(__file__).resolve().parent / "themes"


def _register_bundled_themes(app: Sphinx) -> None:
    """Register official MaatLog HTML themes shipped as package data."""
    for name in ("maatlog-base", "maatlog-default"):
        path = _THEMES_DIR / name
        if path.is_dir():
            app.add_html_theme(name, str(path))


def initialize_build_time(app: Sphinx, config: Config) -> None:
    del config
    if "_maatlog_build_time" not in app.__dict__:
        app.__dict__["_maatlog_build_time"] = resolve_build_time(os.environ, lambda: datetime.now(UTC))


def purge_doc(app: Sphinx, env: BuildEnvironment, docname: str) -> None:
    del app
    cast(MaatlogDomain, env.get_domain("maatlog")).clear_doc(docname)


def merge_info(
    app: Sphinx,
    env: BuildEnvironment,
    docnames: Collection[str],
    other: BuildEnvironment,
) -> None:
    del app
    # Worker envs arrive pickled with domains=None; use domaindata, not get_domain().
    domain = cast(MaatlogDomain, env.get_domain("maatlog"))
    domain.merge(other.domaindata["maatlog"], docnames)


def finalize_domain(app: Sphinx, env: BuildEnvironment) -> None:
    cast(MaatlogDomain, env.get_domain("maatlog")).finalize(MaatlogConfig.from_sphinx(app.config))


def inject_maatlog_page_context(
    app: Sphinx,
    pagename: str,
    templatename: str,
    context: dict[str, Any],
    doctree: nodes.document | None,
) -> str | None:
    """Always inject the stable ``maatlog`` namespace; override post template when available.

    Non-post pages get :func:`empty_context` only when ``context["maatlog"]`` is
    not already set (so Plan 04 archive collectors can pre-seed archive context).
    Post pages always get :func:`build_post_context`.
    Template override to ``maatlog/post.html`` only happens when the selected theme
    can resolve that template (Task 3+). Until then, context is still injected and
    the theme default template is kept so alabaster-based HTML tests stay green.
    """
    del templatename, doctree
    domain = cast(MaatlogDomain, app.env.get_domain("maatlog"))
    posts = cast(dict[str, Post], domain.data["posts_by_docname"])
    post = posts.get(pagename)

    if post is None:
        context.setdefault("maatlog", as_template_mapping(empty_context()))
        return None

    body = context.get("body")
    body_html = body if isinstance(body, str) else None
    context["maatlog"] = as_template_mapping(
        build_post_context(
            post,
            body_html=body_html,
            page_url=page_url_for(app.builder, pagename),
        )
    )
    if theme_can_resolve_template(app, POST_TEMPLATE):
        return POST_TEMPLATE
    return None


def collect_archive_pages(app: Sphinx) -> Iterator[tuple[str, dict[str, Any], str]]:
    """Yield ``(pagename, context, template)`` for each projected archive page.

    Builds context via :func:`archive_context` without mutating domain data.
    Always includes the all-posts archive (even when empty).
    """
    domain = cast(MaatlogDomain, app.env.get_domain("maatlog"))
    index = cast(DomainIndex | None, domain.data.get("index"))
    if index is None:
        return

    config = MaatlogConfig.from_sphinx(app.config)
    pages = project_archives(
        index,
        root=config.archive_docname,
        page_size=config.page_size,
        timezone=config.timezone,
    )
    for page in pages:
        maatlog = as_template_mapping(archive_context(page, app.builder, all_pages=pages))
        yield (
            page.docname,
            {
                "maatlog": maatlog,
                "title": page.key.label,
            },
            ARCHIVE_TEMPLATE,
        )


def setup(app: Sphinx) -> ExtensionMetadata:
    app.require_sphinx("9.1")
    app.setup_extension("myst_parser")
    app.add_domain(MaatlogDomain)
    register_config(app)
    _register_bundled_themes(app)
    app.connect("config-inited", initialize_build_time)
    app.connect("builder-inited", validate_selected_theme)
    app.connect("source-read", capture_source, priority=999)
    app.connect("doctree-read", collect_post, priority=100)
    app.connect("env-purge-doc", purge_doc)
    app.connect("env-merge-info", merge_info)
    app.connect("env-updated", finalize_domain)
    app.connect("html-collect-pages", collect_archive_pages)
    app.connect("html-page-context", inject_maatlog_page_context)
    app.connect("build-finished", cleanup_sources)
    return {
        "version": "0.1.0",
        "env_version": 1,
        "parallel_read_safe": True,
        "parallel_write_safe": False,
    }
