"""Responsive image variants generated with a lazily imported Pillow backend.

Importing this module -- and constructing :class:`PillowImageVariantGenerator`
-- never imports Pillow, so documentation builds with responsive images
disabled (the default) pay nothing for the feature. Pillow is imported only
when :meth:`PillowImageVariantGenerator.describe_backend` runs (and, in later
tasks, when probing or generating variants).
"""

from __future__ import annotations

from typing import Any, Final

from .errors import Diagnostic
from .image_contracts import (
    DEFAULT_ENCODER_PROFILE,
    IMAGE_BACKEND_MISSING,
    BackendInfo,
    EncoderProfile,
    ImageFormat,
    ImageProcessingError,
)

__all__ = [
    "PIPELINE_SCHEMA",
    "PillowImageVariantGenerator",
]

#: Version of the variant pipeline this backend implements. It enters the
#: variant cache key via :class:`BackendInfo`, so bumping it here invalidates
#: every cached variant.
PIPELINE_SCHEMA: Final = 1

_BACKEND_ID: Final = "pillow"

#: Codec version placeholder when the capability exists but Pillow reports no version.
_UNKNOWN_VERSION: Final = "unavailable"

#: Codec version placeholder when the capability itself is missing.
_MISSING_CAPABILITY_VERSION: Final = "absent"


def _read_version(features: Any, name: str, present: bool) -> str:
    """Return Pillow's implementation version for *name*.

    ``"absent"`` when the capability itself is missing, ``"unavailable"`` when
    it exists but no version string can be read, so every backend reports all
    six codec names in a fixed shape.
    """
    if not present:
        return _MISSING_CAPABILITY_VERSION
    try:
        version = features.version(name)
    except Exception:
        return _UNKNOWN_VERSION
    return version if version else _UNKNOWN_VERSION


class PillowImageVariantGenerator:
    """Generates responsive image width variants with Pillow.

    The constructor only stores the encoder profile: it never imports Pillow,
    touches the filesystem, or inspects any image. Every Pillow import happens
    inside the method that needs it, so merely registering this backend costs a
    disabled build nothing.
    """

    def __init__(self, *, encoder: EncoderProfile = DEFAULT_ENCODER_PROFILE) -> None:
        self.encoder = encoder

    def describe_backend(self) -> BackendInfo:
        """Identify this backend precisely enough to key a cache on it.

        Raises :class:`ImageProcessingError` with
        :data:`IMAGE_BACKEND_MISSING` when Pillow cannot be imported or its
        image core cannot initialize. A missing optional capability -- a codec,
        WebP support, LittleCMS -- only shrinks ``supported_formats`` and is
        reported as ``"absent"`` in ``codec_versions``; it never fails the
        backend itself.
        """
        try:
            import PIL
            from PIL import features

            available = {
                "jpg": bool(features.check_codec("jpg")),
                "zlib": bool(features.check_codec("zlib")),
                "webp": bool(features.check_module("webp")),
                "libjpeg_turbo": bool(features.check_feature("libjpeg_turbo")),
                "zlib_ng": bool(features.check_feature("zlib_ng")),
                "littlecms2": bool(features.check_module("littlecms2")),
            }
            codec_versions = tuple(
                sorted((name, _read_version(features, name, present)) for name, present in available.items())
            )
            supported = frozenset(
                image_format
                for image_format, codec in (
                    (ImageFormat.JPEG, "jpg"),
                    (ImageFormat.PNG, "zlib"),
                    (ImageFormat.WEBP, "webp"),
                )
                if available[codec]
            )
            backend_version: str = PIL.__version__
        except (ImportError, OSError) as exc:
            raise ImageProcessingError(
                Diagnostic(
                    code=IMAGE_BACKEND_MISSING,
                    message="Responsive image backend is unavailable",
                    field="maatlog_responsive_images",
                    expected='pip install "maatlog[images]"',
                )
            ) from exc
        return BackendInfo(
            backend_id=_BACKEND_ID,
            backend_version=backend_version,
            codec_versions=codec_versions,
            supported_formats=supported,
            pipeline_schema=PIPELINE_SCHEMA,
        )
