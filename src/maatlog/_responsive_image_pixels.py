"""Oriented, exactly-sized variant encoding with fixed encoder settings.

Private pixel pipeline for the Pillow responsive-image backend (issue #214,
task 3). Decodes source bytes, bakes EXIF orientation into the pixels, resizes
without ever upscaling, strips metadata, and saves with the fixed encoder
profile to the caller-provided unique temporary path. Plain exceptions
propagate: task 5 classifies them at the cache/generate boundary.
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Final

from .image_contracts import EncoderProfile, ImageFormat, VariantRequest, scaled_height

__all__ = ["_encode_variant", "_inspect_variant"]

#: Explicit Pillow save format names, so the ``.tmp`` suffix never decides.
_SAVE_FORMAT_NAMES: Final = {
    ImageFormat.JPEG: "JPEG",
    ImageFormat.PNG: "PNG",
    ImageFormat.WEBP: "WEBP",
}


def _encode_variant(source_bytes: bytes, request: VariantRequest, encoder: EncoderProfile, target: Path) -> None:
    """Encode one variant to *target* (a caller-owned unique temp path).

    Raises ``ValueError`` for an unsupported ``encoder.resample``, a request
    width outside ``1..probe.width`` (MaatLog never upscales), and a decoded
    pixel size that no longer matches the probe dimensions.
    """
    from PIL import Image, ImageOps

    if encoder.resample != "lanczos":
        raise ValueError(f"unsupported resample {encoder.resample!r}")
    if request.width < 1 or request.width > request.probe.width:
        raise ValueError(f"request width {request.width} outside 1..{request.probe.width}")
    height = scaled_height(
        natural_width=request.probe.width,
        natural_height=request.probe.height,
        target_width=request.width,
    )
    with Image.open(BytesIO(source_bytes)) as source:
        source.load()
        pixels = ImageOps.exif_transpose(source)
    # Task 4 seam: call prepare_pixels(pixels) here to expand palette/tRNS
    # and split out the ICC bytes before metadata stripping.
    try:
        if pixels.size != (request.probe.width, request.probe.height):
            raise ValueError("probe dimensions changed")
        if request.width != pixels.width:
            resized = pixels.resize(  # pyright: ignore[reportUnknownMemberType]
                (request.width, height), Image.Resampling.LANCZOS
            )
            pixels.close()
            pixels = resized
        pixels.info.clear()
        pixels.getexif().clear()
        image_format = request.probe.image_format
        save_format = _SAVE_FORMAT_NAMES[image_format]
        if image_format is ImageFormat.JPEG:
            pixels.save(
                target,
                format=save_format,
                quality=encoder.jpeg_quality,
                progressive=encoder.jpeg_progressive,
                optimize=encoder.jpeg_optimize,
                subsampling=encoder.jpeg_subsampling,
                exif=b"",
                icc_profile=None,
            )
        elif image_format is ImageFormat.PNG:
            pixels.save(
                target,
                format=save_format,
                optimize=encoder.png_optimize,
                compress_level=encoder.png_compress_level,
                exif=b"",
                icc_profile=None,
            )
        elif image_format is ImageFormat.WEBP:
            pixels.save(
                target,
                format=save_format,
                quality=encoder.webp_quality,
                method=encoder.webp_method,
                alpha_quality=encoder.webp_alpha_quality,
                exact=encoder.webp_exact,
                lossless=False,
                exif=b"",
                icc_profile=None,
            )
        else:  # pragma: no cover - ImageFormat has exactly three members
            raise ValueError(f"unsupported image format {image_format!r}")
    finally:
        pixels.close()


def _inspect_variant(path: Path, *, image_format: ImageFormat) -> tuple[int, int]:
    """Verify the encoded OUTPUT file and return its ``(width, height)``.

    Runs ``verify`` then reopens and loads, rejecting animated output and a
    format mismatch with ``ValueError``. Corrupt or missing files raise the
    underlying Pillow/OSError untouched.
    """
    # Task 4 seam: extend the second open below with EXIF/GPS/XMP inspection.
    from PIL import Image

    with Image.open(path) as probe:
        probe.verify()
    with Image.open(path) as image:
        image.load()
        if bool(getattr(image, "is_animated", False)):
            raise ValueError(f"animated output at {path}")
        n_frames = getattr(image, "n_frames", 1)
        if isinstance(n_frames, int) and n_frames > 1:
            raise ValueError(f"multi-frame output at {path}")
        expected = _SAVE_FORMAT_NAMES[image_format]
        if image.format != expected:
            raise ValueError(f"format {image.format!r} does not match {expected!r}")
        width, height = image.size
        if width < 1 or height < 1:
            raise ValueError(f"invalid output dimensions {(width, height)}")
        return (width, height)
