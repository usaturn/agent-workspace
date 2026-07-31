from __future__ import annotations

from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from maatlog.errors import MaatlogBuildError
from maatlog.theme_api import (
    CORE_THEME_API,
    ThemeApiVersion,
    ThemeImplementation,
    ThemeManifest,
    is_compatible,
    load_maatlog_section,
    parse_and_validate_manifest,
)


@pytest.mark.parametrize(
    ("manifest", "code"),
    [
        ({}, "maatlog.theme.manifest-invalid"),
        ({"api": "2.0", "implementation": "standalone"}, "maatlog.theme.api-incompatible"),
        ({"api": "1.1", "implementation": "standalone"}, "maatlog.theme.api-incompatible"),
        ({"api": "1.0", "implementation": "unknown"}, "maatlog.theme.manifest-invalid"),
    ],
)
def test_invalid_manifest(manifest: dict[str, Any], code: str) -> None:
    with pytest.raises(MaatlogBuildError, match=code):
        parse_and_validate_manifest(manifest, core_api=ThemeApiVersion(major=1, minor=0))


def test_valid_manifest_inherits_base() -> None:
    manifest = parse_and_validate_manifest(
        {"api": "1.0", "implementation": "inherits-base"},
        core_api=ThemeApiVersion(major=1, minor=0),
    )

    assert manifest == ThemeManifest(
        api=ThemeApiVersion(major=1, minor=0),
        implementation=ThemeImplementation.INHERITS_BASE,
    )


def test_valid_manifest_standalone() -> None:
    manifest = parse_and_validate_manifest(
        {"api": "1.0", "implementation": "standalone", "future_key": True},
        core_api=CORE_THEME_API,
    )

    assert manifest.api == ThemeApiVersion(major=1, minor=0)
    assert manifest.implementation is ThemeImplementation.STANDALONE


def test_core_is_compatible_with_equal_or_lower_minor() -> None:
    core = ThemeApiVersion(major=1, minor=2)

    assert is_compatible(core, ThemeApiVersion(major=1, minor=0))
    assert is_compatible(core, ThemeApiVersion(major=1, minor=2))
    assert not is_compatible(core, ThemeApiVersion(major=1, minor=3))
    assert not is_compatible(core, ThemeApiVersion(major=2, minor=0))


def test_load_maatlog_section_reads_toml() -> None:
    section = load_maatlog_section(
        """
        [maatlog]
        api = "1.0"
        implementation = "standalone"
        ignored = 1
        """
    )

    assert section["api"] == "1.0"
    assert section["implementation"] == "standalone"
    parsed = parse_and_validate_manifest(section, core_api=CORE_THEME_API)
    assert parsed.implementation is ThemeImplementation.STANDALONE


def test_load_maatlog_section_requires_table() -> None:
    with pytest.raises(MaatlogBuildError, match="maatlog.theme.manifest-invalid"):
        load_maatlog_section('api = "1.0"\n')


def test_theme_models_are_frozen_pydantic() -> None:
    version = ThemeApiVersion(major=1, minor=0)
    manifest = ThemeManifest(api=version, implementation=ThemeImplementation.STANDALONE)

    assert isinstance(version, BaseModel)
    assert isinstance(manifest, BaseModel)
    with pytest.raises(ValidationError, match="Instance is frozen"):
        field_name = "major"
        setattr(version, field_name, 2)
