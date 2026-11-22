"""The capability catalogue (library/catalogue.yaml): what a gift can realistically contain, per device target."""

from dataclasses import dataclass
from functools import lru_cache

import yaml

from yaadein.core.config import ROOT

RANK = {"green": 0, "yellow": 1, "red": 2}


@dataclass(frozen=True)
class Capability:
    id: str
    what: str
    phone: str
    desktop: str
    note: str = ""

    def status(self, target: str) -> str:
        """For "both" a part is only as good as its phone rating; for "desktop" use the desktop rating."""
        if target == "desktop":
            return self.desktop
        return max(self.phone, self.desktop, key=RANK.get)


@lru_cache
def catalogue() -> dict[str, Capability]:
    raw = yaml.safe_load((ROOT / "library" / "catalogue.yaml").read_text())
    return {cid: Capability(id=cid, what=c["what"], phone=c["phone"], desktop=c["desktop"], note=c.get("note", ""))
            for group in raw.values() for cid, c in group.items()}


def for_prompt(target: str) -> str:
    return "\n".join(f"- {c.id} [{c.status(target)}]: {c.what}" + (f" ({c.note})" if c.note else "")
                     for c in catalogue().values())
