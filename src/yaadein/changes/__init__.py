"""The change protocol (DESIGN.md §8, loop 3): how a harness gets better without getting worse.

    uv run python -m yaadein.changes propose <component> <target> "<hypothesis>" <file with the change>
    uv run python -m yaadein.changes measure <change id | baseline> <practice|held_out> <objective> <values...>
    uv run python -m yaadein.changes gate <change id>        practice vs the noise band, then held-out
    uv run python -m yaadein.changes decide <change id> accept|reject|revert ["note"]
    uv run python -m yaadein.changes list
    uv run python -m yaadein.changes prune                   lessons that never showed a gain

1. **Atomic and tagged:** one change, its component, target and hypothesis, recorded with its exact text.
2. **Leakage check:** refused if it holds any brief's people (names) or words from their answers (5 words in a
   row): harness changes must stay generic, never fitted to one person (fictional or real).
3. **Noise band first:** the unchanged harness is measured several times per objective; a difference inside
   NOISE_K standard deviations doesn't count.
4. **Gates:** on the practice briefs no objective gets worse beyond the noise band, and extra tokens need a gain
   elsewhere; then the held-out briefs must not get worse either. Then **we** accept it (never automatic).
5. **Pruner:** lessons that were used often but whose repairs worked no better than repairs without a lesson are
   proposed for removal.
Objectives are kept separate and never averaged.
"""

import json
import re
import statistics
from pathlib import Path

from yaadein.core.config import ROOT
from yaadein.core.db import pool as db

OBJECTIVES = {   # name -> +1 when higher is better, -1 when lower is better
    "faithfulness": 1, "variety": 1, "quality": 1, "phone": 1, "build_success": 1, "first_try": 1,
    "cost_tokens": -1, "cost_seconds": -1,
}
COMPONENTS = ("prompt", "rule", "lesson", "topic_set", "kit", "setting")
MIN_RUNS = 3              # measurements per objective (and split) before anything is judged
NOISE_K = 2.0             # the noise band: this many standard deviations of the unchanged harness
NGRAM = 5
MIN_LESSON_USES = 10
SPLITS = json.loads((ROOT / "evals" / "splits.json").read_text())


class ChangeError(Exception):
    pass


# ---- leakage ------------------------------------------------------------------------------------------------------

def _words(text: str) -> list[str]:
    return re.findall(r"[a-z']+", text.lower())


def _grams(text: str) -> set[tuple[str, ...]]:
    w = _words(text)
    return {tuple(w[i:i + NGRAM]) for i in range(len(w) - NGRAM + 1)}


async def leakage(text: str) -> list[str]:
    """What in `text` comes from a person's brief: their names, or 5 words in a row from their answers."""
    names, answers = set(), []
    for f in sorted((ROOT / "evals" / "briefs").glob("*.json")):
        d = json.loads(f.read_text())
        names |= {d["basics"].get(k) for k in ("sender_name", "recipient_name", "nickname")}
        answers += [a["answer"] for a in d["answers"]]
    for r in await db.fetch("SELECT sender_name, recipient_name, nickname FROM gifts"):
        names |= set(r.values())
    for r in await db.fetch("SELECT answer FROM answers"):
        answers.append(r["answer"])
    found = [f"the name '{n}'" for n in sorted(n for n in names if n and len(n) > 2)
             if re.search(rf"(?<!\w){re.escape(n.lower())}(?!\w)", text.lower())]
    mine = _grams(text)
    for a in answers:
        hit = mine & _grams(a or "")
        if hit:
            found.append(f"words from a brief: \"{' '.join(next(iter(hit)))}\"")
            break
    return found


# ---- changes and measurements -------------------------------------------------------------------------------------

async def propose(component: str, target: str, hypothesis: str, change: str) -> int:
    if component not in COMPONENTS:
        raise ChangeError(f"component must be one of {COMPONENTS}")
    leaks = await leakage(f"{hypothesis}\n{change}")
    if leaks:
        raise ChangeError("refused by the leakage check: " + "; ".join(leaks))
    return await db.fetchval("INSERT INTO harness_changes (component, target, hypothesis, change) VALUES ($1, $2, $3, $4) "
                             "RETURNING id", component, target, hypothesis, change)


async def measure(change_id: int | None, split: str, objective: str, values: list[float], run: str | None = None) -> None:
    if objective not in OBJECTIVES:
        raise ChangeError(f"objective must be one of {sorted(OBJECTIVES)}")
    if split not in SPLITS or split == "note":
        raise ChangeError("split is practice or held_out")
    async with db.acquire() as conn, conn.transaction():
        for v in values:
            await conn.execute("INSERT INTO harness_measurements (change_id, split, objective, value, run) "
                               "VALUES ($1, $2, $3, $4, $5)", change_id, split, objective, float(v), run)


async def _values(change_id: int | None, split: str) -> dict[str, list[float]]:
    rows = await db.fetch("SELECT objective, value FROM harness_measurements WHERE change_id IS NOT DISTINCT FROM $1 "
                          "AND split = $2", change_id, split)
    out: dict[str, list[float]] = {}
    for r in rows:
        out.setdefault(r["objective"], []).append(r["value"])
    return out


def compare(base: list[float], new: list[float], direction: int) -> tuple[str, float, float]:
    """(verdict, difference in the better direction, the noise band). verdict: gain | neutral | worse | unknown."""
    if len(base) < MIN_RUNS or len(new) < MIN_RUNS:
        return "unknown", 0.0, 0.0
    band = NOISE_K * statistics.stdev(base) if len(base) > 1 else 0.0
    diff = (statistics.mean(new) - statistics.mean(base)) * direction
    return ("gain" if diff > band else "worse" if diff < -band else "neutral"), diff, band


async def gate(change_id: int) -> dict:
    """Practice: no objective worse beyond the noise band; extra cost only with a gain. Held-out: nothing worse.
    Records the result on the change and returns it."""
    result: dict = {"practice": {}, "held_out": {}, "passed": False, "why": []}
    for split in ("practice", "held_out"):
        base, new = await _values(None, split), await _values(change_id, split)
        for objective in sorted(set(new)):
            verdict, diff, band = compare(base.get(objective, []), new[objective], OBJECTIVES[objective])
            result[split][objective] = {"verdict": verdict, "difference": round(diff, 4), "noise_band": round(band, 4)}
    p, h = result["practice"], result["held_out"]
    if not p:
        result["why"].append("not measured on the practice briefs")
    if any(v["verdict"] == "unknown" for v in [*p.values(), *h.values()]):
        result["why"].append(f"needs {MIN_RUNS}+ runs of the change and of the unchanged harness per objective")
    if any(v["verdict"] == "worse" for v in p.values()):
        result["why"].append("practice: " + ", ".join(o for o, v in p.items() if v["verdict"] == "worse") + " got worse")
    costs = [o for o, v in p.items() if OBJECTIVES[o] < 0 and v["verdict"] == "worse"]
    if costs and not any(v["verdict"] == "gain" for o, v in p.items() if OBJECTIVES[o] > 0):
        result["why"].append("it costs more without a gain elsewhere")
    if not h:
        result["why"].append("not confirmed on the held-out briefs")
    elif any(v["verdict"] == "worse" for v in h.values()):
        result["why"].append("held-out: " + ", ".join(o for o, v in h.items() if v["verdict"] == "worse") + " got worse")
    result["passed"] = not result["why"]
    await db.execute("UPDATE harness_changes SET gates = $2, status = 'measured' WHERE id = $1 "
                     "AND status IN ('proposed', 'measured')", change_id, result)
    return result


async def decide(change_id: int, decision: str, note: str | None = None) -> None:
    """Our decision. Accepting needs the gates passed (gate() first); rejecting or reverting is always possible."""
    row = await db.fetchrow("SELECT status, gates FROM harness_changes WHERE id = $1", change_id)
    if row is None:
        raise ChangeError(f"no change {change_id}")
    status = {"accept": "accepted", "reject": "rejected", "revert": "reverted"}.get(decision)
    if status is None:
        raise ChangeError("decide accept, reject or revert")
    if status == "accepted" and not (row["gates"] or {}).get("passed"):
        raise ChangeError("its gates haven't passed: " + "; ".join((row["gates"] or {}).get("why") or ["not gated yet"]))
    await db.execute("UPDATE harness_changes SET status = $2, note = $3, decided_at = now() WHERE id = $1",
                     change_id, status, note)


# ---- the pruner -----------------------------------------------------------------------------------------------------

async def prune_lessons() -> list[tuple[str, str]]:
    """Lessons used MIN_LESSON_USES+ times whose repairs worked no better than repairs of rules without a lesson."""
    rows = await db.fetch("SELECT rule, (details->>'fixed')::bool fixed, (details->>'lesson')::bool lesson "
                          "FROM harness_events WHERE stage = 'builder' AND kind = 'repair_outcome'")
    without = [r["fixed"] for r in rows if not r["lesson"]]
    base = sum(without) / len(without) if without else None
    out = []
    for rule in sorted({r["rule"] for r in rows if r["lesson"]}):
        mine = [r["fixed"] for r in rows if r["lesson"] and r["rule"] == rule]
        if len(mine) >= MIN_LESSON_USES and base is not None and sum(mine) / len(mine) <= base:
            out.append((rule, f"used {len(mine)} times, fixed {sum(mine) / len(mine):.0%} vs {base:.0%} without a lesson"))
    return out


def lessons_file() -> Path:
    return ROOT / "src" / "yaadein" / "builder" / "prompts" / "lessons.yaml"
