"""Eval: the builder's Director, design step (M3a slice 2). FICTIONAL inputs only.

    uv run python evals/runners/director_design.py [--models gemini-3.6-flash,gemini-3.1-flash-lite] [--repeats 1]

For every model x fixed concept (evals/concepts/rohan-kavu.json: 3 concepts, journey / explore / grows) it runs the
production design step (prompt, code checks, up to 2 repairs) with ONE model (no fallback), and measures:
  ok          a valid design within the repairs
  attempts    1 = valid first try
  first rules the rules the first reply broke
  seconds, tokens
  alternatives  concept parts replaced by their alternative (e.g. the voice note this version can't do)
  objects / effects per scene
Output in evals/results/<timestamp>-director-design/ (git-ignored): runs.jsonl, summary.md, designs/<model>-<n>.json
for reading the designs themselves.
"""

import argparse
import asyncio
import json
import statistics
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "src"))

from yaadein.builder import design as D  # noqa: E402
from yaadein.builder.orchestrator import BuildFailed, Made, StepContext  # noqa: E402
from yaadein.builder.state import BuildState, Issue  # noqa: E402
from yaadein.concepts.brief import build_brief  # noqa: E402
from yaadein.concepts.schemas import Concept  # noqa: E402
from yaadein.core.config import settings  # noqa: E402


@dataclass
class EvalContext(StepContext):
    """A StepContext that keeps attempts in memory instead of the database."""
    attempts: list[dict] = field(default_factory=list)

    async def save(self, status="running", reason=None) -> None:   # nothing to save outside a real build
        self.check()

    async def record(self, step: str, key: str, attempt: int, ok: bool, made: Made, issues: list[Issue]) -> None:
        self.attempts.append({"step": step, "key": key, "output": made.output, "attempt": attempt, "ok": ok, "model": made.model, "tokens": made.tokens,
                              "seconds": round(made.seconds, 1), "rules": sorted({i.rule for i in issues}),
                              "issues": [i.model_dump() for i in issues]})


async def one(model: str, n: int, concept: Concept, brief, target: str, vibe: str | None, out: Path) -> dict:
    s = settings()
    s.director_model, s.director_fallback_model = model, ""
    from uuid import uuid4
    ctx = EvalContext(0, BuildState(gift_id=uuid4(), concept_id=0))
    row = {"model": model, "concept": n, "title": concept.title, "structure": concept.structure}
    try:
        design = await D.design_gift(ctx, brief, concept, target, vibe)
        row["ok"] = True
        (out / "designs" / f"{model}-{n}.json").write_text(design.model_dump_json(indent=1))
        row["alternatives"] = sum(len(sc.used_alternatives) for sc in design.scenes)
        row["objects"] = [len(sc.objects) for sc in design.scenes]
        row["effects"] = [len(sc.effects) for sc in design.scenes]
    except BuildFailed as e:
        row["ok"], row["error"] = False, str(e)[:500]
    except Exception as e:   # provider errors: recorded, the eval goes on
        row["ok"], row["error"] = False, f"{type(e).__name__}: {e}"[:500]
    row["attempts"] = len(ctx.attempts)
    row["first_rules"] = ctx.attempts[0]["rules"] if ctx.attempts else []
    row["seconds"] = round(sum(a["seconds"] for a in ctx.attempts), 1)
    row["tokens"] = sum(a["tokens"] or 0 for a in ctx.attempts)
    row["trace"] = ctx.attempts
    return row


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="gemini-3.6-flash,gemini-3.1-flash-lite")
    ap.add_argument("--repeats", type=int, default=1)
    a = ap.parse_args()
    fixed = json.loads((ROOT / "evals" / "concepts" / "rohan-kavu.json").read_text())
    b = json.loads((ROOT / "evals" / "briefs" / f"{fixed['brief']}.json").read_text())
    brief = build_brief(b["basics"], b["answers"], b["facts"])
    concepts = [Concept.model_validate(c) for c in fixed["concepts"]]
    out = ROOT / "evals" / "results" / f"{datetime.now():%Y%m%d-%H%M}-director-design"
    (out / "designs").mkdir(parents=True)
    rows = []
    for _ in range(a.repeats):
        for model in a.models.split(","):
            for n, concept in enumerate(concepts):
                row = await one(model, n, concept, brief, fixed["target"], fixed["vibe"], out)
                rows.append(row)
                print(f"{model:<24} {n} {concept.title[:28]:<28} ok={row['ok']} attempts={row['attempts']} "
                      f"first={row['first_rules']} {row['seconds']}s {row['tokens']} tok", flush=True)
                with (out / "runs.jsonl").open("a") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
    lines = ["# Director design eval", "", "| model | ok | valid first try | mean attempts | mean s | mean tokens |",
             "|---|---|---|---|---|---|"]
    for model in a.models.split(","):
        rs = [r for r in rows if r["model"] == model]
        lines.append(f"| {model} | {sum(r['ok'] for r in rs)}/{len(rs)} | {sum(r['attempts'] == 1 and r['ok'] for r in rs)}"
                     f"/{len(rs)} | {statistics.mean(r['attempts'] for r in rs):.1f} | "
                     f"{statistics.mean(r['seconds'] for r in rs):.0f} | {statistics.mean(r['tokens'] for r in rs):.0f} |")
    (out / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines), f"\n\nresults: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    asyncio.run(main())
