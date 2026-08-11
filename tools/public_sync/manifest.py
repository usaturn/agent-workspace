from __future__ import annotations

import tomllib
from pathlib import Path, PurePosixPath
from typing import Any

from tools.public_sync.model import Manifest

_TOP_LEVEL_KEYS = frozenset({"version", "public_remote", "public_path", "paths"})
_PATH_SECTION_KEYS = frozenset({"shared", "parent", "public"})


class ManifestError(ValueError):
    """The ownership manifest is malformed or unsafe."""


def _normalize(raw: str) -> PurePosixPath:
    path = PurePosixPath(raw)
    if (
        not raw
        or not path.parts
        or path.is_absolute()
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise ManifestError(f"unsafe path: {raw!r}")
    return path


def _require_str(value: Any, key: str) -> str:
    if not isinstance(value, str):
        raise ManifestError(f"{key} must be a string")
    return value


def _parse_path_list(raw: Any, key: str) -> tuple[PurePosixPath, ...]:
    if not isinstance(raw, list):
        raise ManifestError(f"paths.{key} must be an array of strings")
    paths: list[PurePosixPath] = []
    seen: set[PurePosixPath] = set()
    for item in raw:
        if not isinstance(item, str):
            raise ManifestError(f"paths.{key} must be an array of strings")
        path = _normalize(item)
        if path in seen:
            raise ManifestError(f"duplicate path in {key}: {path.as_posix()!r}")
        seen.add(path)
        paths.append(path)
    return tuple(paths)


def _is_ancestor_or_equal(a: PurePosixPath, b: PurePosixPath) -> bool:
    return a == b or a in b.parents


def _reject_cross_ownership_overlap(
    left: tuple[PurePosixPath, ...],
    right: tuple[PurePosixPath, ...],
    left_name: str,
    right_name: str,
) -> None:
    for left_path in left:
        for right_path in right:
            if _is_ancestor_or_equal(left_path, right_path) or _is_ancestor_or_equal(
                right_path, left_path
            ):
                raise ManifestError(
                    f"ownership overlap between {left_name} and {right_name}: "
                    f"{left_path.as_posix()!r} vs {right_path.as_posix()!r}"
                )


def load_manifest(path: Path) -> Manifest:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ManifestError(f"cannot read manifest: {path}") from exc

    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ManifestError(f"invalid TOML: {exc}") from exc

    if not isinstance(data, dict):
        raise ManifestError("manifest root must be a table")

    unknown = set(data) - _TOP_LEVEL_KEYS
    if unknown:
        raise ManifestError(f"unknown top-level keys: {sorted(unknown)}")
    missing = _TOP_LEVEL_KEYS - set(data)
    if missing:
        raise ManifestError(f"missing top-level keys: {sorted(missing)}")

    version = data["version"]
    if not isinstance(version, int) or isinstance(version, bool):
        raise ManifestError("version must be an integer")
    if version != 1:
        raise ManifestError(f"unsupported manifest version: {version}")

    public_remote = _require_str(data["public_remote"], "public_remote")
    public_path = _normalize(_require_str(data["public_path"], "public_path"))

    paths = data["paths"]
    if not isinstance(paths, dict):
        raise ManifestError("paths must be a table")
    unknown_paths = set(paths) - _PATH_SECTION_KEYS
    if unknown_paths:
        raise ManifestError(f"unknown paths keys: {sorted(unknown_paths)}")
    missing_paths = _PATH_SECTION_KEYS - set(paths)
    if missing_paths:
        raise ManifestError(f"missing paths keys: {sorted(missing_paths)}")

    shared = _parse_path_list(paths["shared"], "shared")
    parent = _parse_path_list(paths["parent"], "parent")
    public = _parse_path_list(paths["public"], "public")

    _reject_cross_ownership_overlap(shared, parent, "shared", "parent")
    _reject_cross_ownership_overlap(shared, public, "shared", "public")

    return Manifest(
        version=version,
        public_remote=public_remote,
        public_path=public_path,
        shared=shared,
        parent=parent,
        public=public,
    )
