"""Eval: does retrieval put the right kit component in front of the Matcher? (M4) Local models only.

    uv run python evals/runners/retrieval.py

Labelled pairs (element description -> the component that fits):
  - every "fits" verdict the Matcher gave in past builds (dev database; it saw the WHOLE kit), with the element's
    description from the Director's design;
  - HAND, written here.
Reports recall@1/3/6 overall and per kind, and every miss. Output in evals/results/<timestamp>-retrieval/.
"""

import asyncio
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "src"))

from yaadein import retrieval as R  # noqa: E402
from yaadein.builder.design import SceneDesign  # noqa: E402
from yaadein.builder.match import KIND, elements  # noqa: E402
from yaadein.core.db import pool as db  # noqa: E402

HAND = [
    ("the inside of an old passenger train at night, rain streaking the window", "env", "kit:env/train_interior@2"),
    ("a calm hallway in a hospital with a long bench along the wall", "env", "kit:env/quiet_corridor@1"),
    ("a small city balcony with potted plants and two chairs", "env", "kit:env/balcony@1"),
    ("standing at the edge of a sea cliff watching the sunset", "env", "kit:env/cliff_viewpoint@1"),
    ("a packet of murukku that can be torn open", "prop", "kit:prop/snack_packet@1"),
    ("a bedside reading lamp that glows when held", "prop", "kit:prop/desk_lamp@1"),
    ("two steel tumblers of south indian filter coffee", "prop", "kit:prop/coffee_tumblers@1"),
    ("fireflies blinking softly in the night air", "fx", "kit:fx/fireflies@1"),
    ("dust floating in a beam of light", "fx", "kit:fx/dust_motes@1"),
    ("flower petals drifting down slowly", "fx", "kit:fx/petals@2"),
    ("a warm glow slowly growing around something", "fx", "kit:fx/glow_grow@1"),
]


async def from_builds() -> list[tuple[str, str, str]]:
    rows = await db.fetch("SELECT state FROM builds WHERE state ? 'scenes'")
    out = set()
    for r in rows:
        for s in r["state"].get("scenes", []):
            if not s.get("design") or not s.get("matches"):
                continue
            try:
                desc = {eid: (KIND[role], what) for eid, role, what in elements(SceneDesign.model_validate(s["design"]))}
            except Exception:   # noqa: BLE001 (an old state shape)
                continue
            for m in s["matches"]:
                if m.get("verdict") == "fits" and m.get("component") and m["element"] in desc:
                    kind, what = desc[m["element"]]
                    if kind != "cam":
                        out.add((what, kind, m["component"]))
    return sorted(out)


async def main() -> None:
    await db.open_pool()
    try:
        await R.sync_seed()
        ix = await R.index()
        pairs = [("hand", *p) for p in HAND] + [("builds", *p) for p in await from_builds()]
        results = []
        for src, what, kind, want in pairs:
            refs = [h.ref for h in ix.search(what, kind, None, k=6)]
            rank = refs.index(want) + 1 if want in refs else None
            results.append((src, what, kind, want, rank, refs[:3]))
    finally:
        await db.close_pool()
    out = ROOT / "evals" / "results" / f"{datetime.now():%Y%m%d-%H%M}-retrieval"
    out.mkdir(parents=True)

    def recall(rows, k):
        return f"{sum(1 for r in rows if r[4] and r[4] <= k)}/{len(rows)}"
    lines = [f"# Retrieval eval: {len(ix.cards)} components in the kit, {len(results)} labelled elements", "",
             "| set | recall@1 | recall@3 | recall@6 |", "|---|---|---|---|"]
    for name, rows in [("all", results), *[(k, [r for r in results if r[2] == k]) for k in ("env", "prop", "fx")],
                       ("from builds", [r for r in results if r[0] == "builds"])]:
        lines.append(f"| {name} | {recall(rows, 1)} | {recall(rows, 3)} | {recall(rows, 6)} |")
    lines += ["", "## Not first"] + [f"- [{r[0]}] {r[1][:90]} -> wanted {r[3]}, rank {r[4]}, got {r[5]}"
                                    for r in results if r[4] != 1]
    (out / "report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    asyncio.run(main())
