"""MaatLog Theme API versioning and selected-theme validation."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, Never, cast

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator
from sphinx.application import Sphinx

from .errors import Diagnostic, MaatlogBuildError

MANIFEST_FILENAME: Final = "maatlog-theme.toml"


class ThemeImplementation(StrEnum):
    INHERITS_BASE = "inherits-base"
    STANDALONE = "standalone"


class ThemeApiVersion(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    major: int
    minor: int

    @field_validator("major", "minor")
    @classmethod
    def _non_negative(cls, value: int) -> int:
        if value < 0:
            msg = "version components must be non-negative"
            raise ValueError(msg)
        return value

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}"


class ThemeManifest(BaseModel):
    """Parsed `[maatlog]` table from `maatlog-theme.toml`.

    Unknown keys are ignored so minor extensions stay forward-compatible.
    """

    model_config = ConfigDict(frozen=True, extra="ignore")

    api: ThemeApiVersion
    implementation: ThemeImplementation


CORE_THEME_API: Final = ThemeApiVersion(major=1, minor=0)


def is_compatible(core: ThemeApiVersion, theme: ThemeApiVersion) -> bool:
    """Return True when *theme* is compatible with *core* API.

    Same major is required; theme minor must not exceed core minor.
    """
    return core.major == theme.major and theme.minor <= core.minor


def is_html_theme_builder(builder: object) -> bool:
    """Return True for builders that select an HTML theme."""
    return getattr(builder, "name", None) in {"html", "dirhtml"}


def parse_api_version(value: object, *, theme_name: str | None = None) -> ThemeApiVersion:
    """Parse a dotted ``major.minor`` Theme API version string."""
    if not isinstance(value, str):
        _invalid_manifest(
            field="api",
            value=value,
            expected='a version string like "1.0"',
            theme_name=theme_name,
        )
    parts = value.split(".")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        _invalid_manifest(
            field="api",
            value=value,
            expected='a version string like "1.0"',
            theme_name=theme_name,
        )
    major_s, minor_s = parts
    # Reject padded forms like "01.0" while still accepting "1.0".
    if major_s != str(int(major_s)) or minor_s != str(int(minor_s)):
        _invalid_manifest(
            field="api",
            value=value,
            expected='a version string like "1.0"',
            theme_name=theme_name,
        )
    return ThemeApiVersion(major=int(major_s), minor=int(minor_s))


def parse_and_validate_manifest(
    manifest: object,
    *,
    core_api: ThemeApiVersion,
    theme_name: str | None = None,
    inheritance_chain: Sequence[str] | None = None,
) -> ThemeManifest:
    """Parse a `[maatlog]` mapping and enforce core API compatibility.

    Raises:
        MaatlogBuildError: with ``maatlog.theme.manifest-invalid`` or
            ``maatlog.theme.api-incompatible``.
    """
    chain_value = None if inheritance_chain is None else ",".join(inheritance_chain)
    if not isinstance(manifest, Mapping):
        _invalid_manifest(
            field="maatlog",
            value=manifest,
            expected="a TOML table",
            theme_name=theme_name,
        )
    fields = cast(Mapping[str, Any], manifest)

    if "api" not in fields:
        _invalid_manifest(
            field="api",
            value=None,
            expected='a version string like "1.0"',
            theme_name=theme_name,
        )
    if "implementation" not in fields:
        _invalid_manifest(
            field="implementation",
            value=None,
            expected='"inherits-base" or "standalone"',
            theme_name=theme_name,
        )

    api = parse_api_version(fields["api"], theme_name=theme_name)
    implementation_raw = fields["implementation"]
    if implementation_raw not in {item.value for item in ThemeImplementation}:
        _invalid_manifest(
            field="implementation",
            value=implementation_raw,
            expected='"inherits-base" or "standalone"',
            theme_name=theme_name,
        )

    try:
        parsed = ThemeManifest.model_validate(
            {
                "api": api,
                "implementation": implementation_raw,
                **{key: value for key, value in fields.items() if key not in {"api", "implementation"}},
            }
        )
    except ValidationError:
        _invalid_manifest(
            field="maatlog",
            value=dict(fields),
            expected="api and implementation fields",
            theme_name=theme_name,
        )

    if not is_compatible(core_api, parsed.api):
        message = "Theme API is incompatible with MaatLog core"
        if chain_value is not None:
            message = f"{message} (chain={chain_value})"
        raise MaatlogBuildError(
            [
                Diagnostic(
                    code="maatlog.theme.api-incompatible",
                    message=message,
                    source=theme_name,
                    field="api",
                    value=str(parsed.api),
                    expected=f"major={core_api.major} and minor<={core_api.minor}",
                )
            ]
        )
    return parsed


def load_maatlog_section(toml_text: str, *, theme_name: str | None = None) -> dict[str, Any]:
    """Load the required `[maatlog]` table from a theme manifest document."""
    try:
        document = tomllib.loads(toml_text)
    except tomllib.TOMLDecodeError as error:
        _invalid_manifest(
            field="maatlog-theme.toml",
            value=str(error),
            expected="valid TOML",
            theme_name=theme_name,
        )
    section = document.get("maatlog")
    if not isinstance(section, dict):
        _invalid_manifest(
            field="maatlog",
            value=section,
            expected="a [maatlog] table",
            theme_name=theme_name,
        )
    return cast(dict[str, Any], section)


def validate_selected_theme(app: Sphinx) -> None:
    """Validate the selected HTML theme's MaatLog Theme API manifest.

    Non-HTML builders are skipped. When the selected theme root has no
    ``maatlog-theme.toml``, validation is deferred so non-theme HTML tests keep
    working until official themes land; missing-manifest enforcement is added
    with those themes. Present manifests are always parsed and version-checked.
    """
    builder = app.builder
    if not is_html_theme_builder(builder):
        return

    theme = getattr(builder, "theme", None)
    if theme is None:
        return

    theme_dirs = theme.get_theme_dirs()
    if not theme_dirs:
        return

    inheritance_chain = tuple(Path(path).name for path in theme_dirs)
    manifest_path = Path(theme_dirs[0]) / MANIFEST_FILENAME
    if not manifest_path.is_file():
        # Full ``maatlog.theme.manifest-missing`` enforcement lands with official themes.
        return

    section = load_maatlog_section(
        manifest_path.read_text(encoding="utf-8"),
        theme_name=theme.name,
    )
    parse_and_validate_manifest(
        section,
        core_api=CORE_THEME_API,
        theme_name=theme.name,
        inheritance_chain=inheritance_chain,
    )


def _invalid_manifest(
    *,
    field: str,
    value: object,
    expected: str,
    theme_name: str | None = None,
) -> Never:
    raise MaatlogBuildError(
        [
            Diagnostic(
                code="maatlog.theme.manifest-invalid",
                message="Invalid MaatLog theme manifest",
                source=theme_name,
                field=field,
                value=None if value is None else repr(value),
                expected=expected,
            )
        ]
    )
