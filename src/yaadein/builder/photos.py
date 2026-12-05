"""The sender's photos in a built gift (M5): which ones the gift shows, their captions as texts the sender can edit,
and the files themselves, resized for the web.

- The design puts a photo (P1, P2 ... as the brief labels them) on an object; matching gives that object a kit photo
  component with the photo's id ("p1") as its parameter (match.set_photos).
- The script step records the photos the scenes use, in the manifest (`photos`: file, size, caption text id) and in
  the build state (which upload each one is), and adds each caption as an editable ("photos.p1", source "caption").
- Verify and package write the files into the gift's media/ folder: media/p1.jpg, at most MAX_SIDE on the long
  side (the cleaned upload has no metadata already; re-encoding keeps it that way).

Only photos the scenes show are shipped: an unused photo never leaves our storage (the validator checks it too).
"""

import io
from pathlib import Path
from uuid import UUID

from PIL import Image

from yaadein.core import kit, storage
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q
from yaadein.core.schemas.scene import Editable, Photo, photo_params

MAX_SIDE = 1280           # long side, px: sharp on a phone, ~150-250 KB a photo (the gift's load budget is 5 MB)
QUALITY = 82
MAX_CAPTION = 80


def used(scenes: list[dict]) -> list[str]:
    """The photo ids the scripted scenes show, in order of first use."""
    cat, out = kit.catalogue(), []
    for s in scenes:
        for p in s.get("props", []):
            c = cat.get(p.get("use", ""))
            for name in photo_params(c) if c else []:
                pid = (p.get("params") or {}).get(name)
                if pid and pid not in out:
                    out.append(pid)
    return out


def fitted(width: int, height: int) -> tuple[int, int]:
    s = min(1.0, MAX_SIDE / max(width, height))
    return max(1, round(width * s)), max(1, round(height * s))


async def manifest_part(gift_id: UUID, scenes: list[dict], labels: dict[str, UUID]) -> tuple[dict, dict, dict]:
    """(photos for the manifest, caption editables, photo id -> upload id) for the photos the scenes show.
    labels: the brief's "P1" -> upload id."""
    rows = {r["id"]: r for r in await db.fetch(Q.list_photos, gift_id)}
    photos, editables, uploads = {}, {}, {}
    for pid in used(scenes):
        upload = labels.get(pid.upper())
        row = rows.get(upload) if upload else None
        if row is None:            # the photo was removed since the design: the validator reports it (unknown_photo)
            continue
        w, h = fitted(row["width"] or MAX_SIDE, row["height"] or MAX_SIDE)
        caption = (row["caption"] or "").strip()
        eid = f"photos.{pid}" if caption else None
        if eid:
            editables[eid] = Editable(value=caption[:MAX_CAPTION], kind="short-text", max_chars=MAX_CAPTION,
                                      max_lines=2, source="caption").model_dump()
        photos[pid] = Photo(file=f"media/{pid}.jpg", width=w, height=h, caption=eid).model_dump()
        uploads[pid] = str(upload)
    return photos, editables, uploads


def web_copy(data: bytes) -> bytes:
    img = Image.open(io.BytesIO(data)).convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=QUALITY, optimize=True, progressive=True)   # no exif: no metadata
    return out.getvalue()


async def write_media(gift_id: UUID, uploads: dict[str, str], folder: Path) -> None:
    """The gift's photo files into folder/media/ (p1.jpg ...)."""
    if not uploads:
        return
    rows = {str(r["id"]): r for r in await db.fetch(Q.list_photos, gift_id)}
    (folder / "media").mkdir(parents=True, exist_ok=True)
    for pid, upload in uploads.items():
        row = rows.get(upload)
        if row is None:
            continue
        (folder / "media" / f"{pid}.jpg").write_bytes(web_copy(storage.get(row["storage_key"])))
