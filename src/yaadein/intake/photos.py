"""Photo processing: fix rotation, read the date, remove ALL metadata (phone photos carry GPS), resize. JPEG, PNG,
WebP, and HEIC (iPhone) when pillow-heif is installed.

The stored copy never contains the original metadata, so a published gift can't leak where a photo was taken.
"""

import io
from dataclasses import dataclass
from datetime import datetime

from PIL import Image, ImageOps, UnidentifiedImageError

try:                       # iPhone photos (HEIC/HEIF): read through pillow-heif when it's installed
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIC = True
except ImportError:        # without it, a HEIC file gets a clear message (below) instead of "can't read"
    HEIC = False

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
        if not HEIC and _is_heic(data):
            raise PhotoError("iPhone photos (HEIC) can't be read here yet: please choose it as a JPEG "
                             "(on the iPhone: Settings > Camera > Formats > Most Compatible).") from None
        raise PhotoError("That file isn't a photo we can read (use JPEG, PNG, WebP or HEIC).") from None
    taken = _taken_at(img)
    img = ImageOps.exif_transpose(img).convert("RGB")
    full = _jpeg(img, MAX_SIDE)
    w, h = Image.open(io.BytesIO(full)).size
    return ProcessedPhoto(image=full, thumb=_jpeg(img, THUMB_SIDE), width=w, height=h, taken_at=taken)


def _is_heic(data: bytes) -> bool:
    """An ISO media file whose brand is HEIC/HEIF ("ftypheic", "ftypmif1" ...)."""
    return data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1")
