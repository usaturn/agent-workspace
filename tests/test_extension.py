from datetime import UTC, datetime
from types import SimpleNamespace
from typing import cast
from unittest.mock import create_autospec

import pytest
from sphinx.application import Sphinx
from sphinx.config import Config

import maatlog
from maatlog.config import CONFIG_VALUES, validate_config
from maatlog.extension import (
    finalize_domain,
    initialize_build_time,
    inject_maatlog_page_context,
    merge_info,
    purge_doc,
)
from maatlog.metadata import capture_source, cleanup_sources, collect_post
from maatlog.theme_api import validate_selected_theme


def test_setup_registers_domain_and_myst(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    app = create_autospec(Sphinx, instance=True)
    app.setup_extension.side_effect = calls.append

    metadata = maatlog.setup(app)

    app.add_domain.assert_called_once()
    assert calls == ["myst_parser"]
    assert metadata.get("parallel_read_safe") is True
    assert metadata.get("parallel_write_safe") is False


def test_setup_registers_config_values_and_validation_handler() -> None:
    app = create_autospec(Sphinx, instance=True)

    maatlog.setup(app)

    assert app.add_config_value.call_count == len(CONFIG_VALUES)
    assert app.connect.call_args_list == [
        (("config-inited", validate_config), {}),
        (("config-inited", initialize_build_time), {}),
        (("builder-inited", validate_selected_theme), {}),
        (("source-read", capture_source), {"priority": 999}),
        (("doctree-read", collect_post), {"priority": 100}),
        (("env-purge-doc", purge_doc), {}),
        (("env-merge-info", merge_info), {}),
        (("env-updated", finalize_domain), {}),
        (("html-page-context", inject_maatlog_page_context), {}),
        (("build-finished", cleanup_sources), {}),
    ]


def test_initialize_build_time_keeps_one_build_local_value(monkeypatch: pytest.MonkeyPatch) -> None:
    app = cast(Sphinx, SimpleNamespace())
    config = cast(Config, object())
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1785542400")

    initialize_build_time(app, config)
    first_build_time = cast(datetime, app.__dict__["_maatlog_build_time"])
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1785628800")
    initialize_build_time(app, config)

    assert first_build_time == datetime(2026, 8, 1, tzinfo=UTC)
    assert cast(datetime, app.__dict__["_maatlog_build_time"]) is first_build_time
