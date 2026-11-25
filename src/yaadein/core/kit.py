"""The scene kit's catalogue: every component version's metadata (library/kit/<kind>/<name>/<version>/component.json).

In M0 the kit lives in the repo; later the files move to object storage, Postgres holds the records and Qdrant the
search index (DESIGN.md §4.3.1). Gift-specific draft components are passed in alongside the kit.
"""

import json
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


@lru_cache
def catalogue() -> dict[str, KitComponent]:
    """ref (kit:env/train_interior@2) -> metadata, for every version in the kit."""
    return load_dir(KIT_DIR)


def dump(component: KitComponent) -> str:
    return json.dumps(component.model_dump(mode="json"), indent=2)
