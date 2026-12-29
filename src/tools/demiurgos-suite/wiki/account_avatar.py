"""Account avatar normalization (account-avatar).

The optional account avatar is a cosmetic, account-scoped image. This module
owns the pure payload contract shared by the API and its tests: accept only a
``data:image/<webp|png|jpeg>;base64,`` URL, decode it as a real raster image
with Pillow, center-crop it to a square, downscale it to at most 128x128 and
re-encode it to WebP so the stored data URL is tiny (a few KB) and carries no
EXIF or arbitrary metadata. Anything else raises :class:`AvatarError`.
"""

from __future__ import annotations

import base64
import binascii
import io
from typing import Final

from PIL import Image

#: Largest stored side, in pixels (both axes).
AVATAR_MAX_SIDE: Final[int] = 128
#: Hard cap for the decoded binary before re-encoding.
AVATAR_MAX_INPUT_BYTES: Final[int] = 256 * 1024
#: Hard cap for the stored data URL (characters, ASCII).
AVATAR_MAX_DATA_URL_CHARS: Final[int] = 64 * 1024
#: Reject absurd dimensions before Pillow allocates anything large.
AVATAR_MAX_PIXELS: Final[int] = 16_000_000

_ALLOWED_MIMES: Final[tuple[str, ...]] = ("image/webp", "image/png", "image/jpeg")
_ALLOWED_FORMATS: Final[tuple[str, ...]] = ("WEBP", "PNG", "JPEG")
_QUALITY_STEPS: Final[tuple[int, ...]] = (80, 60, 40)


class AvatarError(ValueError):
    """Raised when an avatar payload is missing, invalid, or too large."""


def _decode_payload(data_url: str) -> bytes:
    if not isinstance(data_url, str):
        raise AvatarError("avatar payload must be a string")
    meta, separator, encoded = data_url.partition(",")
    if not separator or not meta.startswith("data:") or not meta.endswith(";base64"):
        raise AvatarError("avatar payload must be a base64 data URL")
    mime = meta[len("data:") : -len(";base64")]
    if mime not in _ALLOWED_MIMES:
        raise AvatarError(f"unsupported avatar mime: {mime!r}")
    compact = "".join(encoded.split())
    if not compact:
        raise AvatarError("avatar payload is empty")
    try:
        raw = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise AvatarError("avatar payload is not valid base64") from exc
    if not raw:
        raise AvatarError("avatar payload is empty")
    if len(raw) > AVATAR_MAX_INPUT_BYTES:
        raise AvatarError("avatar payload exceeds the input size cap")
    return raw


def _load_square(raw: bytes) -> Image.Image:
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            if probe.format not in _ALLOWED_FORMATS:
                raise AvatarError(f"unsupported avatar format: {probe.format!r}")
            probe.verify()
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
            width, height = image.size
            if width <= 0 or height <= 0:
                raise AvatarError("avatar image has no pixels")
            if width * height > AVATAR_MAX_PIXELS:
                raise AvatarError("avatar image dimensions are too large")
            side = min(width, height)
            left = (width - side) // 2
            top = (height - side) // 2
            square = image.crop((left, top, left + side, top + side))
            if square.mode not in ("RGB", "RGBA"):
                square = square.convert("RGBA" if "A" in square.mode or "transparency" in image.info else "RGB")
            target = min(side, AVATAR_MAX_SIDE)
            if target != side:
                square = square.resize((target, target), Image.LANCZOS)
            return square.copy()
    except AvatarError:
        raise
    except Exception as exc:  # Pillow raises many error types for bad bytes
        raise AvatarError("avatar payload is not a decodable image") from exc


def normalize_avatar(data_url: str) -> str:
    """Validate *data_url* and return the compact WebP data URL to store."""
    raw = _decode_payload(data_url)
    square = _load_square(raw)
    for side in (square.width, min(square.width, 96), min(square.width, 64)):
        candidate = square
        if side != square.width:
            candidate = square.resize((side, side), Image.LANCZOS)
        for quality in _QUALITY_STEPS:
            buffer = io.BytesIO()
            candidate.save(buffer, format="WEBP", quality=quality, method=6)
            encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
            data = f"data:image/webp;base64,{encoded}"
            if len(data) <= AVATAR_MAX_DATA_URL_CHARS:
                return data
    raise AvatarError("avatar could not be compacted under the size cap")
