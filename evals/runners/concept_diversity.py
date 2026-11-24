"""Eval: how different are the 3 concepts of a round, per generation strategy? (FICTIONAL briefs only.)

    uv run python evals/runners/concept_diversity.py --strategies parallel,sequential,plan \\
        --personas rohan-kavu,anoop-amma,zoya-meher --repeats 1

For every persona x repeat x strategy it generates one real round (Gemini, the production generator code) and
measures:
  memory overlap   mean pairwise Jaccard of the answers each concept uses (lower = more different)
  distinct peaks   share of concept pairs whose signature scenes use disjoint answers (higher = more different)
  inventions       details the faithfulness judge still flags after repair (lower = more faithful)
  issues           code-check problems left after repair
  first / all      seconds until the first card and until all 3 cards
  calls            model calls made (by provider)
Models come from core/config.py (generator, planner and judge are different models, each with its own limits).

Output in evals/results/<timestamp>-concept-diversity/ (git-ignored):
  runs.jsonl    every run with its concepts and metrics
  summary.md    mean and range per strategy, per persona and overall
  blind/        each round's 3 cards with the strategy hidden (Set A/B/C), for your ranking
  key.json      which set is which strategy (open only after ranking)
"""

import argparse
import asyncio
import itertools
import json
import random
import statistics
import time
from datetime import datetime
from pathlib import Path

from yaadein.concepts import generator
from yaadein.concepts.brief import build_brief
from yaadein.core import llm
from yaadein.core.config import settings

ROOT = Path(__file__).resolve().parents[2]
BRIEFS = ROOT / "evals" / "briefs"
CALLS: dict[str, int] = {}

_real_complete_json = llm.complete_json


async def _counting_complete_json(model, *args, **kwargs):
    CALLS[model] = CALLS.get(model, 0) + 1
    return await _real_complete_json(model, *args, **kwargs)


llm.complete_json = _counting_complete_json   # the generator calls llm.complete_json through the module


def load(persona: str):
    d = json.loads((BRIEFS / f"{persona}.json").read_text())
    return build_brief(d["basics"], d["answers"], d["facts"])


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0


def metrics(cards: list[dict]) -> dict:
    mems = [set(n for s in c["concept"]["scenes"] for n in s["uses_answers"]) for c in cards]
    peaks = [set(n for s in c["concept"]["scenes"] if s["signature"] for n in s["uses_answers"]) for c in cards]
    pairs = list(itertools.combinations(range(len(cards)), 2))
    return {
        "n_cards": len(cards),
        "overlap": round(statistics.mean(jaccard(mems[i], mems[j]) for i, j in pairs), 3) if pairs else None,
        "distinct_peaks": round(sum(not (peaks[i] & peaks[j]) for i, j in pairs) / len(pairs), 3) if pairs else None,
        "inventions": sum(len(c["checks"]["inventions"]) for c in cards),
        "issues": sum(len(c["checks"]["issues"]) for c in cards),
    }


async def one_round(persona: str, strategy: str) -> dict:
    brief = load(persona)
    judge = settings().judge_model or settings().concept_model   # the configured judge (see core/config.py)
    CALLS.clear()
    t0, first, cards, errors = time.monotonic(), None, [], []
    async for slot, result in generator.generate_round(brief, "both", None, [0, 1, 2], strategy=strategy,
                                                       judge_model=judge):
        if isinstance(result, Exception):
            errors.append(f"slot {slot}: {result}")
            continue
        first = first or round(time.monotonic() - t0, 1)
        cards.append({"slot": slot, "structure": result.concept.structure, "concept": result.concept.model_dump(),
                      "checks": result.checks_json()})
    cards.sort(key=lambda c: c["slot"])
    return {"persona": persona, "strategy": strategy, "judge": judge, "cards": cards, "errors": errors,
            "first_s": first, "all_s": round(time.monotonic() - t0, 1), "calls": dict(CALLS), **metrics(cards)}


def fmt(values: list) -> str:
    values = [v for v in values if v is not None]
    if not values:
        return "–"
    mean = statistics.mean(values)
    return f"{mean:.2f}" if len(values) == 1 else f"{mean:.2f} ({min(values):.2f}–{max(values):.2f})"


def summary(runs: list[dict], strategies: list[str], personas: list[str]) -> str:
    cols = [("overlap", "memory overlap ↓"), ("distinct_peaks", "distinct peaks ↑"), ("inventions", "inventions ↓"),
            ("issues", "issues ↓"), ("first_s", "first card s"), ("all_s", "all cards s")]
    out = ["# Concept diversity eval", "", f"{datetime.now():%Y-%m-%d %H:%M}, {len(runs)} rounds. "
           "Values: mean (min–max) over repeats. FICTIONAL briefs.", ""]
    for scope in [*personas, "ALL"]:
        out += [f"## {scope}", "", "| strategy | " + " | ".join(c[1] for c in cols) + " | calls/round | failed slots |",
                "|---|" + "---|" * (len(cols) + 2)]
        for s in strategies:
            rs = [r for r in runs if r["strategy"] == s and (scope == "ALL" or r["persona"] == scope)]
            if not rs:
                continue
            calls = statistics.mean(sum(r["calls"].values()) for r in rs)
            failed = sum(len(r["errors"]) for r in rs)
            out.append(f"| {s} | " + " | ".join(fmt([r[c] for r in rs]) for c, _ in cols) + f" | {calls:.1f} | {failed} |")
        out.append("")
    return "\n".join(out)


def blind_page(persona: str, repeat: int, sets: list[tuple[str, dict]]) -> str:
    out = [f"# {persona}, repeat {repeat + 1}", "",
           "Which set of 3 ideas would you rather choose from? Rank the sets (best first) in ranking.md.", ""]
    for label, run in sets:
        out += [f"## Set {label}", ""]
        for c in run["cards"]:
            k = c["concept"]
            out += [f"### {k['title']}  ({c['structure']})", "", k["logline"], ""]
            for s in k["scenes"]:
                star = "★ " if s["signature"] else ""
                lines = " / ".join(f"“{t}”" for t in s["text_on_screen"])
                out.append(f"- {star}**{s['title']}**: {s['what_happens']}" + (f"  \n  {lines}" if lines else ""))
            out.append("")
    return "\n".join(out)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategies", default="parallel,sequential,plan")
    ap.add_argument("--personas", default="rohan-kavu,anoop-amma,zoya-meher")
    ap.add_argument("--repeats", type=int, default=1)
    args = ap.parse_args()
    strategies, personas = args.strategies.split(","), args.personas.split(",")

    out = ROOT / "evals" / "results" / f"{datetime.now():%Y%m%d-%H%M}-concept-diversity"
    (out / "blind").mkdir(parents=True, exist_ok=True)
    runs, key, rng = [], {}, random.Random(42)
    total, n = len(personas) * args.repeats * len(strategies), 0
    with (out / "runs.jsonl").open("w") as log:
        for persona in personas:
            for repeat in range(args.repeats):
                group = []
                for strategy in rng.sample(strategies, len(strategies)):   # vary order: fairer under rate limits
                    n += 1
                    print(f"[{n}/{total}] {persona} r{repeat + 1} {strategy} …", flush=True)
                    try:
                        run = await one_round(persona, strategy)
                    except Exception as e:   # record it and keep going: one bad round mustn't lose the rest
                        run = {"persona": persona, "strategy": strategy, "judge": None, "cards": [],
                               "errors": [f"round failed: {type(e).__name__}: {e}"], "first_s": None, "all_s": None,
                               "calls": dict(CALLS), **metrics([])}
                    run["repeat"] = repeat
                    print(f"    cards={run["n_cards"]} overlap={run['overlap']} peaks={run['distinct_peaks']} "
                          f"inventions={run['inventions']} issues={run['issues']} first={run['first_s']}s "
                          f"all={run['all_s']}s calls={run['calls']} errors={len(run['errors'])}", flush=True)
                    log.write(json.dumps(run, ensure_ascii=False) + "\n")
                    log.flush()
                    runs.append(run)
                    group.append(run)
                labels = rng.sample("ABCDEFG"[:len(group)], len(group))
                sets = sorted(zip(labels, group), key=lambda x: x[0])
                key[f"{persona}-r{repeat + 1}"] = {label: run["strategy"] for label, run in sets}
                (out / "blind" / f"{persona}-r{repeat + 1}.md").write_text(blind_page(persona, repeat, sets))

    (out / "summary.md").write_text(summary(runs, strategies, personas))
    (out / "key.json").write_text(json.dumps(key, indent=1))
    (out / "ranking.md").write_text("# Your ranking (best first), e.g. `B > A > C`\n\n"
                                    + "\n".join(f"- {k}: " for k in key) + "\n")
    print(f"\nDone. {out.relative_to(ROOT)}/summary.md   blind sets: blind/   rank in: ranking.md")


if __name__ == "__main__":
    asyncio.run(main())
