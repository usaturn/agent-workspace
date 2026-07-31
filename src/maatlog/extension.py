import os
from datetime import UTC, datetime

from sphinx.application import Sphinx
from sphinx.config import Config
from sphinx.util.typing import ExtensionMetadata

from .clock import resolve_build_time
from .config import register_config
from .domain import MaatlogDomain
from .metadata import capture_source, cleanup_sources, collect_post


def initialize_build_time(app: Sphinx, config: Config) -> None:
    del config
    if "_maatlog_build_time" not in app.__dict__:
        app.__dict__["_maatlog_build_time"] = resolve_build_time(os.environ, lambda: datetime.now(UTC))


def setup(app: Sphinx) -> ExtensionMetadata:
    app.require_sphinx("9.1")
    app.setup_extension("myst_parser")
    app.add_domain(MaatlogDomain)
    register_config(app)
    app.connect("config-inited", initialize_build_time)
    app.connect("source-read", capture_source, priority=999)
    app.connect("doctree-read", collect_post, priority=100)
    app.connect("build-finished", cleanup_sources)
    return {
        "version": "0.1.0",
        "env_version": 1,
        "parallel_read_safe": False,
        "parallel_write_safe": False,
    }
