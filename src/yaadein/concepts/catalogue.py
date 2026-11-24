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


def _clip(text: str, n: int) -> str:
    """Shorten at a word boundary (descriptions are hints; the id carries most of the meaning)."""
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def for_prompt(target: str) -> str:
    """Compact, grouped by rating (it goes into every concept call, so tokens matter). Notes only where they change
    a decision (yellow/red)."""
    groups = {"green": [], "yellow": [], "red": []}
    for c in catalogue().values():
        status = c.status(target)
        what = _clip(c.what, 55 if status == "green" else 80)
        groups[status].append(f"{c.id}: {what}" + (f" ({_clip(c.note, 90)})" if c.note and status != "green" else ""))
    titles = {"green": "GREEN (ready to use)", "yellow": "YELLOW (custom work or simplified)", "red": "RED (not possible)"}
    return "\n".join(f"{titles[k]}:\n" + "\n".join(f"- {line}" for line in v) for k, v in groups.items() if v)
