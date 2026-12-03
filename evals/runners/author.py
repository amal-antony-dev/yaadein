"""Eval: the Author (M3b) on the component briefs of a real Director design. FICTIONAL inputs only.

    uv run python evals/runners/author.py evals/results/<run>-director-design/designs/<file>.json [--only name ...]

Matches the design (the production Matcher), plans the component briefs, and runs the production Author on every
prop and effect brief (in parallel, as in a build). Every attempt is recorded in author_attempts (build_id null).
Output in evals/results/<timestamp>-author/ (git-ignored): report.md, briefs.json (reusable by build_gift --briefs),
components/ (what passed), shots/ (every attempt's screenshots).
"""

import argparse
import asyncio
import json
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).parent))

from director_design import EvalContext  # noqa: E402
from yaadein.builder import author as A  # noqa: E402
from yaadein.builder import match as M  # noqa: E402
from yaadein.builder import player_build  # noqa: E402
from yaadein.builder.design import GiftDesign  # noqa: E402
from yaadein.builder.orchestrator import run_parallel  # noqa: E402
from yaadein.builder.state import BuildState, ComponentBrief, ComponentState  # noqa: E402
from yaadein.core import harness, storage  # noqa: E402
from yaadein.core.db import pool as db  # noqa: E402

NAMES = ["Rohan", "Kavya", "Kavu"]


async def briefs_for(ctx, design: GiftDesign) -> dict[str, ComponentBrief]:
    matches, planned = [], {}
    for i, scene in enumerate(design.scenes):
        m = await M.match_scene(ctx, i, scene, design.theme.style, NAMES, planned)
        planned.update({v.brief.name: v.brief.what for v in m.verdicts if v.brief and v.brief.name not in planned})
        matches.append((i, m))
    return M.briefs_from(matches, design)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("design", type=Path)
    ap.add_argument("--briefs", type=Path, help="reuse a briefs.json instead of matching again")
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    out = ROOT / "evals" / "results" / f"{datetime.now():%Y%m%d-%H%M}-author"
    out.mkdir(parents=True)
    await db.open_pool()
    try:
        design = GiftDesign.model_validate_json(a.design.read_text())
        ctx = EvalContext(0, BuildState(gift_id=uuid4(), concept_id=0))
        if a.briefs:
            briefs = {k: ComponentBrief.model_validate(v) for k, v in json.loads(a.briefs.read_text()).items()}
        else:
            briefs = await briefs_for(ctx, design)
        (out / "briefs.json").write_text(json.dumps({k: b.model_dump() for k, b in briefs.items()}, indent=1))
        todo = {k: b for k, b in briefs.items() if b.kind in A.KINDS and (not a.only or k in a.only)}
        print(f"{len(briefs)} briefs; Author builds {len(todo)}: {sorted(todo)}", flush=True)
        ctx.state.components = {k: ComponentState(brief=b) for k, b in todo.items()}
        shutil.rmtree(player_build.components_dir(0), ignore_errors=True)
        start = datetime.now().astimezone()
        t0 = time.monotonic()
        async with harness.collecting(None):    # the Author's signals are kept, as in a real build
            errors = await run_parallel(list(todo), lambda n: A.build_one(ctx, n))
        rows = await db.fetch("SELECT * FROM author_attempts WHERE build_id IS NULL AND created_at >= $1 ORDER BY component, attempt", start)
    finally:
        await db.close_pool()

    lines = [f"# Author eval: {a.design.stem}", "",
             f"{len(todo)} components; {sum(c.status == 'done' for c in ctx.state.components.values())} passed; "
             f"{len(rows)} attempts; {sum(r['tokens'] or 0 for r in rows)} tokens; {time.monotonic() - t0:.0f}s"
             + (f"; errors: {errors}" if errors else ""), ""]
    for name, c in sorted(ctx.state.components.items()):
        lines += [f"## {name} ({c.brief.kind}): {c.status.upper()}" + (f" -> {c.ref}" if c.ref else ""), "",
                  f"Brief: {c.brief.what}", ""]
        for r in (r for r in rows if r["component"] == name):
            j = r["judge"]
            judged = f"judge {j['model']}: {j['score']}/5 {'ok' if j['looks_like_brief'] else 'NOT it'}" if j else "unjudged"
            lines.append(f"- attempt {r['attempt']} ({r['model']}, {r['seconds']:.0f}s): "
                         f"{'PASSED' if r['passed'] else 'failed: ' + (r['reason'] or '')[:300]} | {judged}")
            if j and j.get("problems"):
                lines.append(f"  - judge notes: {'; '.join(j['problems'][:4])}")
            for key in r["screenshots"]:
                dest = out / "shots" / f"{name}-{r['attempt']}-{Path(key).name}"
                dest.parent.mkdir(exist_ok=True)
                shutil.copy(storage.local_path(key), dest)
        lines.append("")
    comps = player_build.components_dir(0)
    if comps.is_dir():
        shutil.copytree(comps, out / "components")
    (out / "report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nresults: {out}")


if __name__ == "__main__":
    asyncio.run(main())
