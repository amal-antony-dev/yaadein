"""The scene kit's catalogue: every component version's metadata (library/kit/<kind>/<name>/<version>/component.json).

In M0 the kit lives in the repo; later the files move to object storage, Postgres holds the records and Qdrant the
search index (DESIGN.md §4.3.1). Gift-specific draft components are passed in alongside the kit.
"""

import json
from contextvars import ContextVar, Token
from functools import lru_cache
from pathlib import Path

from yaadein.core.config import ROOT
from yaadein.core.schemas.scene import KitComponent

KIT_DIR = ROOT / "library" / "kit"


def load_dir(directory: Path) -> dict[str, KitComponent]:
    out = {}
    for path in sorted(directory.glob("*/*/*/component.json")):
        c = KitComponent.model_validate_json(path.read_text())
        if c.ref in out:
            raise ValueError(f"duplicate component {c.ref} ({path})")
        out[c.ref] = c
    return out


# a build's own components (gift:<kind>/<name>@draftN, written by the Author), seen alongside the kit by everything
# that runs for that build (the script step, the validator, packaging, publishing)
_gift: ContextVar[dict[str, KitComponent]] = ContextVar("gift_components", default={})


@lru_cache
def _kit() -> dict[str, KitComponent]:
    return load_dir(KIT_DIR)


def catalogue() -> dict[str, KitComponent]:
    """ref (kit:env/train_interior@2) -> metadata, for every version in the kit, plus the current build's own
    components (use_gift_components)."""
    extra = _gift.get()
    return {**_kit(), **extra} if extra else _kit()


catalogue.cache_clear = _kit.cache_clear     # type: ignore[attr-defined]  (components built by hand since start)


def superseded(ref: str) -> bool:
    """A kit component with a newer STABLE version (e.g. train_interior@1 once @2 is stable): new gifts get the newer
    one, gifts that pinned the old one keep it. A newer candidate doesn't count: it isn't proven yet."""
    cat = catalogue()
    c = cat.get(ref)
    if c is None or not str(c.version).isdigit():
        return False
    return any(o.id == c.id and o.status == "stable" and str(o.version).isdigit() and int(o.version) > int(c.version)
               for o in cat.values())


def current(c: KitComponent) -> bool:
    """Offered to new gifts: stable or candidate, and not superseded."""
    return c.status in ("stable", "candidate") and not superseded(c.ref)


def use_gift_components(directory: Path | None) -> Token:
    """From now on (in this task and the tasks it starts), the catalogue includes this folder's gift components."""
    found = load_dir(directory) if directory is not None and directory.is_dir() else {}
    bad = [r for r in found if not r.startswith("gift:")]
    if bad:
        raise ValueError(f"a gift's own components must have gift: ids: {bad}")
    return _gift.set(found)


def reset_gift_components(token: Token) -> None:
    _gift.reset(token)


def dump(component: KitComponent) -> str:
    return json.dumps(component.model_dump(mode="json"), indent=2)
