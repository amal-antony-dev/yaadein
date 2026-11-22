"""Photo processing: fix rotation, read the date, remove ALL metadata (phone photos carry GPS), resize.

The stored copy never contains the original metadata, so a published gift can't leak where a photo was taken.
"""

import io
from dataclasses import dataclass
from datetime import datetime

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 15 * 1024 * 1024
MAX_SIDE = 2048      # stored copy
THUMB_SIDE = 512     # previews and (later) the vision pass
DATE_TAG, EXIF_IFD = 36867, 0x8769   # DateTimeOriginal inside the Exif sub-directory


class PhotoError(ValueError):
    pass


@dataclass
class ProcessedPhoto:
    image: bytes
    thumb: bytes
    width: int
    height: int
    taken_at: datetime | None


def _taken_at(img: Image.Image) -> datetime | None:
    try:
        raw = img.getexif().get_ifd(EXIF_IFD).get(DATE_TAG)
        return datetime.strptime(raw, "%Y:%m:%d %H:%M:%S") if raw else None
    except (ValueError, TypeError, KeyError):
        return None


def _jpeg(img: Image.Image, side: int) -> bytes:
    copy = img.copy()
    copy.thumbnail((side, side))
    out = io.BytesIO()
    copy.save(out, "JPEG", quality=85, optimize=True)   # no exif= argument: metadata is dropped
    return out.getvalue()


def process(data: bytes) -> ProcessedPhoto:
    if len(data) > MAX_BYTES:
        raise PhotoError("Photo is too large (max 15 MB).")
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError):
        raise PhotoError("That file isn't a photo we can read (use JPEG, PNG or WebP).") from None
    taken = _taken_at(img)
    img = ImageOps.exif_transpose(img).convert("RGB")
    full = _jpeg(img, MAX_SIDE)
    w, h = Image.open(io.BytesIO(full)).size
    return ProcessedPhoto(image=full, thumb=_jpeg(img, THUMB_SIDE), width=w, height=h, taken_at=taken)
