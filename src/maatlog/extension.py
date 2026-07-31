from sphinx.application import Sphinx
from sphinx.util.typing import ExtensionMetadata

from .config import register_config
from .domain import MaatlogDomain


def setup(app: Sphinx) -> ExtensionMetadata:
    app.require_sphinx("9.1")
    app.setup_extension("myst_parser")
    app.add_domain(MaatlogDomain)
    register_config(app)
    return {
        "version": "0.1.0",
        "env_version": 1,
        "parallel_read_safe": False,
        "parallel_write_safe": False,
    }
