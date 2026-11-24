"""Harness health report: what the harnesses did over a period, from harness_events (DESIGN.md §8, loop 2).

    uv run python evals/runners/harness_health.py [--days 7]

Shows rates, not just counts (a rule broken in 30% of turns is a different problem from 3 breaks in 1,000), so it
can point at what to change next. Contains no personal content: the events don't hold any.
"""

import argparse
import asyncio
from collections import Counter

from yaadein.core.db import pool as db


def pct(n: int, d: int) -> str:
    return f"{n} ({100 * n / d:.0f}%)" if d else f"{n}"


def table(rows: list[tuple], header: tuple) -> list[str]:
    if not rows:
        return ["_none_", ""]
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out + [""]


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    days = ap.parse_args().days
    await db.open_pool()
    ev = await db.fetch("SELECT stage, kind, rule, model, details FROM harness_events "
                        "WHERE at > now() - make_interval(days => $1)", days)
    await db.close_pool()
    by = Counter((e["stage"], e["kind"]) for e in ev)
    rules = lambda stage, kind: Counter(e["rule"] for e in ev if e["stage"] == stage and e["kind"] == kind)  # noqa: E731
    out = [f"# Harness health, last {days} days", "", f"{len(ev)} events.", ""]

    # ---- intake
    turns = by[("intake", "turn")]
    out += ["## Intake", "", f"- interviewer turns: **{turns}**; regenerations: {pct(by[('intake', 'regenerate')], turns)}; "
            f"forced moves: {pct(by[('intake', 'forced_move')], turns)}; failed turns: {by[('intake', 'turn_failed')]}",
            f"- rejected actions: {by[('intake', 'rejected')]} ({dict(rules('intake', 'rejected'))}); busy: {by[('intake', 'busy')]}",
            "", "**Rules the interviewer breaks** (share of turns)", ""]
    out += table([(r, pct(n, turns)) for r, n in rules("intake", "regenerate").most_common()], ("rule", "regenerations"))
    answered, skipped = rules("intake", "answer"), rules("intake", "skip")
    topics = sorted(set(answered) | set(skipped), key=lambda t: -(answered[t] + skipped[t]))
    out += ["**What senders skip** (per topic)", ""]
    out += table([(t, answered[t] + skipped[t], pct(skipped[t], answered[t] + skipped[t])) for t in topics],
                 ("topic", "asked", "skipped"))
    taps = sum(1 for e in ev if e["kind"] == "answer" and e["details"].get("tapped"))
    cp = rules("intake", "checkpoint")
    out += [f"- answers by tap: {pct(taps, by[('intake', 'answer')])}; stopped early (\"that's enough\"): "
            f"{by[('intake', 'done_early')]}; checkpoint: share more {cp['more']}, see ideas {cp['ideas']}", ""]

    # ---- concepts
    concepts = [e for e in ev if e["stage"] == "concepts" and e["kind"] == "concept"]
    n = len(concepts)
    out += ["## Concepts", "",
            f"- concepts generated: **{n}**; clean first time: {pct(sum(1 for c in concepts if not c['details'].get('repaired') and c['details'].get('clean')), n)}; "
            f"needed a repair: {pct(sum(1 for c in concepts if c['details'].get('repaired')), n)}; still with findings: "
            f"{pct(sum(1 for c in concepts if not c['details'].get('clean')), n)}; unchecked (judge failed): "
            f"{pct(sum(1 for c in concepts if not c['details'].get('judged', True)), n)}",
            f"- rounds: {dict(rules('concepts', 'round'))}; jobs failed: {by[('concepts', 'job_failed')]}; planner fallbacks: "
            f"{by[('concepts', 'planner_fallback')]}; schema fixes: {dict(rules('concepts', 'schema_fix'))}",
            "", "**Problems found in concepts** (first attempt vs. after repair)", ""]
    issues = [e for e in ev if e["stage"] == "concepts" and e["kind"] in ("issue", "invention")]
    keys = Counter(e["rule"] for e in issues)
    out += table([(k, sum(1 for e in issues if e["rule"] == k and e["details"].get("phase") == "first"),
                   sum(1 for e in issues if e["rule"] == k and e["details"].get("phase") == "after_repair"))
                  for k, _ in keys.most_common()], ("finding", "first attempt", "left after repair"))
    out += ["**What senders do with ideas**", "",
            f"- chosen by structure: {dict(rules('concepts', 'chosen'))}; asked for different ideas: {by[('concepts', 'more_ideas')]}",
            f"- tweaks: {dict(rules('concepts', 'tweak'))}; conflicts explained: "
            f"{rules('concepts', 'refine')['conflict']}; reverts: {by[('concepts', 'revert')]}; accepted: {by[('concepts', 'accept')]}",
            f"- target: {dict(rules('concepts', 'target'))}; vibe: {dict(rules('concepts', 'vibe'))}", ""]

    # ---- providers
    llm = [e for e in ev if e["stage"] == "llm"]
    out += ["## Model providers", ""]
    out += table([(m, k, c) for (m, k), c in Counter((e["model"], e["kind"]) for e in llm).most_common()],
                 ("model", "problem", "count"))
    print("\n".join(out))


if __name__ == "__main__":
    asyncio.run(main())
