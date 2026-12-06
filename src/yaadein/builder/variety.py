"""Variety across gifts (M5 slice 4): no two gifts should feel like the same template with new words.

- At design time the Director is shown how recent gifts looked (style, light, font, base colour: theme settings only,
  never anyone's content) and asked for something else unless the memories call for it.
- Code checks the design's look against them (`look_repeated`): the same style AND light as two or more recent gifts,
  or as one recent gift with nearly the same base colour. It is asked ONCE: a second design with the same look stands
  (the memories may really need it; a build never fails for variety). Recorded as a harness signal either way.
- After packaging, the inspector compares kit components with recent gifts (`similar_gift`, advisory) and flags a
  gift whose scenes all move the camera the same way (`same_camera`, advisory).
"""

from dataclasses import dataclass
from uuid import UUID

from yaadein.builder.state import Issue
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q

RECENT = 6
SAME_BASE = 0.12            # distance between two base colours (RGB 0-1, euclidean) that reads as "the same"


@dataclass(frozen=True)
class Look:
    style: str
    lighting: str
    font: str
    base: str               # the palette's first colour (the background)


async def recent_looks(gift_id: UUID, limit: int = RECENT) -> list[Look]:
    out = []
    for r in await db.fetch(Q.recent_looks, gift_id, limit):
        t = r["theme"] or {}
        if t.get("style") and t.get("palette"):
            out.append(Look(t["style"], t.get("lighting", ""), t.get("font", ""), t["palette"][0].lower()))
    return out


def describe(recent: list[Look]) -> str:
    """For the Director's prompt."""
    if not recent:
        return "No recent gifts to compare with."
    lines = [f"- {x.style}, {x.lighting} light, {x.font} font, background {x.base}" for x in recent]
    return ("How the most recent gifts looked (other people's gifts; theme settings only):\n" + "\n".join(lines)
            + "\nMake this one look different (another style, light or palette) unless these memories truly call for "
              "one of those looks.")


def _rgb(hex_: str) -> tuple[float, float, float]:
    h = hex_.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def distance(a: str, b: str) -> float:
    try:
        return sum((x - y) ** 2 for x, y in zip(_rgb(a), _rgb(b))) ** 0.5
    except ValueError:
        return 1.0


def look_issues(style: str, lighting: str, palette: list[str], recent: list[Look]) -> list[Issue]:
    same = [x for x in recent if x.style == style and x.lighting == lighting]
    if not same:
        return []
    near = palette and any(distance(palette[0], x.base) < SAME_BASE for x in same)
    if len(same) >= 2 or near:
        return [Issue(path="theme", rule="look_repeated", message=(
            f"{len(same)} of the last {len(recent)} gifts already look like this ({style} with {lighting} light"
            + (", nearly the same background" if near else "") + "): choose another style, light or palette, "
            "unless these memories truly need this look (then keep it, and it stands)"))]
    return []


def same_camera(script) -> list[Issue]:
    """Advisory: every scene (3 or more) moves the camera with the same kit move."""
    moves = []
    for s in script.scenes:
        cam = next((c for c in s.timeline if c.do == "camera"), None)
        moves.append(cam.use if cam else None)
    if len(moves) >= 3 and len(set(moves)) == 1 and moves[0]:
        return [Issue(path="gift:variety", rule="same_camera", message=(
            f"every scene moves the camera the same way ({moves[0]}): mixing moves makes the story feel less like "
            f"a slideshow"))]
    return []
