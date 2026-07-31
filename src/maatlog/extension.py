import os
from collections.abc import Collection
from datetime import UTC, datetime
from typing import cast

from sphinx.application import Sphinx
from sphinx.config import Config
from sphinx.environment import BuildEnvironment
from sphinx.util.typing import ExtensionMetadata

from .clock import resolve_build_time
from .config import MaatlogConfig, register_config
from .domain import MaatlogDomain
from .metadata import capture_source, cleanup_sources, collect_post
from .theme_api import validate_selected_theme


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


def setup(app: Sphinx) -> ExtensionMetadata:
    app.require_sphinx("9.1")
    app.setup_extension("myst_parser")
    app.add_domain(MaatlogDomain)
    register_config(app)
    app.connect("config-inited", initialize_build_time)
    app.connect("builder-inited", validate_selected_theme)
    app.connect("source-read", capture_source, priority=999)
    app.connect("doctree-read", collect_post, priority=100)
    app.connect("env-purge-doc", purge_doc)
    app.connect("env-merge-info", merge_info)
    app.connect("env-updated", finalize_domain)
    app.connect("build-finished", cleanup_sources)
    return {
        "version": "0.1.0",
        "env_version": 1,
        "parallel_read_safe": True,
        "parallel_write_safe": False,
    }
