"""Eval: the builder's Matcher (M3a slice 2b) on real Director designs. FICTIONAL inputs only.

    uv run python evals/runners/matcher.py evals/results/<run>-director-design/designs/*.json

For each design it runs the production match step per scene (prompt, code checks, up to 2 repairs) and reports
the verdicts (fits / part_of_setting / almost / no), the attempts, and the merged component briefs, so we can judge
whether the fits are real and whether the briefs are buildable and free of personal content.
Output in evals/results/<timestamp>-matcher/ (git-ignored): runs.jsonl and summary.md.
"""

import asyncio
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).parent))

from director_design import EvalContext  # noqa: E402
from yaadein.builder import match as M  # noqa: E402
from yaadein.builder.design import GiftDesign  # noqa: E402
from yaadein.builder.orchestrator import StepFailed  # noqa: E402
from yaadein.builder.state import BuildState  # noqa: E402

NAMES = ["Rohan", "Kavya", "Kavu"]   # the fictional rohan-kavu brief


async def main() -> None:
    files = [Path(p) for p in sys.argv[1:]]
    out = ROOT / "evals" / "results" / f"{datetime.now():%Y%m%d-%H%M}-matcher"
    out.mkdir(parents=True)
    lines = ["# Matcher eval", ""]
    for f in files:
        design = GiftDesign.model_validate_json(f.read_text())
        ctx = EvalContext(0, BuildState(gift_id=uuid4(), concept_id=0))
        matches, verdicts, failed, planned = [], Counter(), [], {}
        for i, scene in enumerate(design.scenes):
            try:
                m = await M.match_scene(ctx, i, scene, design.theme.style, NAMES, planned)
                matches.append((i, m))
                planned.update({v.brief.name: v.brief.what for v in m.verdicts if v.brief and v.brief.name not in planned})
                verdicts.update(v.verdict for v in m.verdicts)
                for v in m.verdicts:
                    print(f"  {f.stem} s{i} {v.element:<22} {v.verdict:<16} {v.component or ''} {v.params or ''} "
                          f"{v.missing or ''}", flush=True)
            except StepFailed as e:
                failed.append(f"scene {i}: {e}")
                print(f"  {f.stem} s{i} FAILED: {e}", flush=True)
        briefs = M.briefs_from(matches, design)
        row = {"design": f.stem, "verdicts": dict(verdicts), "failed": failed,
               "attempts": [a["attempt"] for a in ctx.attempts], "first_rules": [a["rules"] for a in ctx.attempts if a["attempt"] == 1],
               "tokens": sum(a["tokens"] or 0 for a in ctx.attempts),
               "briefs": {n: b.model_dump(exclude_defaults=True) for n, b in briefs.items()},
               "matches": [[v.model_dump(exclude_defaults=True) for v in m.verdicts] for _, m in matches]}
        with (out / "runs.jsonl").open("a") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        lines += [f"## {f.stem}", f"verdicts: {dict(verdicts)}; scenes failed: {len(failed)}; "
                  f"repairs: {sum(a > 1 for a in row['attempts'])}; tokens: {row['tokens']}", ""]
        lines += [f"- **{n}** ({b.kind}{', extends ' + b.base if b.base else ''}; scenes {b.used_in}): {b.what}"
                  for n, b in briefs.items()] + [""]
    (out / "summary.md").write_text("\n".join(lines))
    print("\n".join(lines), f"\nresults: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    asyncio.run(main())
