"""File storage for photos, voice notes and published gift files.

Local directory for development; an object-storage implementation (R2/S3) will sit behind the same two functions.
Keys are opaque paths like "gifts/<gift_id>/photos/<upload_id>.jpg".
"""

import shutil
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


def exists(key: str) -> bool:
    return _path(key).is_file()


def local_path(key: str) -> Path:
    """The file behind a key (local storage only; object storage will serve signed URLs instead)."""
    return _path(key)


def put_tree(prefix: str, source: Path) -> None:
    """Copy a whole folder under a key prefix (a gift's player build)."""
    dest = _path(prefix)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(source, dest)


def delete_prefix(prefix: str) -> None:
    p = _path(prefix)
    if p.is_dir():
        shutil.rmtree(p)
    elif p.exists():
        p.unlink()
