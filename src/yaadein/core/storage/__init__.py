"""File storage for photos, voice notes and published gift files.

Local directory for development; an object-storage implementation (R2/S3) will sit behind the same two functions.
Keys are opaque paths like "gifts/<gift_id>/photos/<upload_id>.jpg".
"""

from pathlib import Path

from yaadein.core.config import settings


def _path(key: str) -> Path:
    root = settings().storage_dir.resolve()
    p = (root / key).resolve()
    if root not in p.parents:
        raise ValueError(f"invalid storage key: {key}")
    return p


def put(key: str, data: bytes) -> None:
    p = _path(key)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def get(key: str) -> bytes:
    return _path(key).read_bytes()
