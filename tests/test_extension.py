from unittest.mock import create_autospec

import pytest
from sphinx.application import Sphinx

import maatlog
from maatlog.config import CONFIG_VALUES, validate_config


def test_setup_registers_domain_and_myst(monkeypatch: pytest.MonkeyPatch):
    calls: list[str] = []
    app = create_autospec(Sphinx, instance=True)
    app.setup_extension.side_effect = calls.append

    metadata = maatlog.setup(app)

    app.add_domain.assert_called_once()
    assert calls == ["myst_parser"]
    assert metadata.get("parallel_read_safe") is False
    assert metadata.get("parallel_write_safe") is False


def test_setup_registers_config_values_and_validation_handler():
    app = create_autospec(Sphinx, instance=True)

    maatlog.setup(app)

    assert app.add_config_value.call_count == len(CONFIG_VALUES)
    app.connect.assert_called_once_with("config-inited", validate_config)
