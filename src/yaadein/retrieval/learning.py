"""Retrieval that learns (M4): a memory of what retrieval showed, what was chosen and how it turned out.

Recording (always on): the match step logs each element's search (shown components, the Matcher's choice); the
final play-through marks a chosen component "contradicted" when it found a problem with that element; packaging a
verified gift marks the rest "verified". Counters per component and per (kind, phrase, component) pair are updated
once per transition, so re-run steps never count twice; they outlive the gift and hold no personal content.

Using it (only when settings.retrieval_learning is on, after the final evals show it helps):
  A. a track record: a Beta-smoothed success rate nudges close calls (never a clear text match), and one slot of
     the top K goes to the best rarely-shown candidate, so new components get a chance;
  B. pair memory: a component contradicted for a kind of use ("lamp on a shelf") is pushed down for that use only;
  C. aliases: generic phrases a component was verified for join its card, so later searches find it by them.
Phrases are leakage-checked: no names of the gift's people, no quotes or digits, a few plain words.
"""

import re

from yaadein.core.db import pool as db

STOP = {"a", "an", "the", "of", "on", "in", "at", "with", "and", "or", "to", "for", "by", "from", "that", "which",
        "small", "little", "big", "large", "old", "new", "soft", "warm", "simple", "low", "poly", "slightly", "very",
        "is", "are", "its", "their", "his", "her", "it", "as", "into", "onto", "near", "beside"}
PHRASE_WORDS = 4
MAX_ALIASES = 8
PRIOR_A = PRIOR_B = 2.0        # Beta prior: a new component starts at 0.5 and moves only with real outcomes
PRIOR_WEIGHT = 0.5             # in reranker-score units (they span ~ -11..+8): a tie-breaker, never decisive
PAIR_PENALTY = 1.0             # per contradiction of this component for this kind of use, capped
PAIR_CAP = 3.0


def phrase(text: str) -> str:
    """A short generic phrase for an element: its first few content words ("brass lamp shelf temple")."""
    words = [w for w in re.findall(r"[a-z]+", text.lower()) if w not in STOP and len(w) > 2]
    return " ".join(words[:PHRASE_WORDS])


def leak_free(p: str, names: list[str]) -> bool:
    return bool(p) and len(p) <= 40 and not re.search(r"\d", p) and not any(
        n and re.search(rf"(?<!\w){re.escape(n.lower())}(?!\w)", p) for n in names)


# ---- recording ------------------------------------------------------------------------------------------------------

async def record_search(build_id: int, scene: int, element: str, kind: str, query: str, shown: list[dict],
                        chosen: str | None, verdict: str) -> None:
    async with db.acquire() as conn, conn.transaction():
        new = await conn.fetchval(
            "INSERT INTO retrieval_log (build_id, scene, element, kind, query, shown, chosen, verdict) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8) ON CONFLICT (build_id, scene, element) DO NOTHING RETURNING id",
            build_id, scene, element, kind, query, shown, chosen, verdict)
        if new is None:
            return                     # logged before (a resumed step): counted already
        await conn.execute("UPDATE kit_components SET shown = shown + 1 WHERE ref = ANY($1::text[])",
                           [s["ref"] for s in shown])
        if chosen:
            await conn.execute("UPDATE kit_components SET chosen = chosen + 1 WHERE ref = $1", chosen)


async def contradicted(build_id: int, element: str, rule: str) -> None:
    """The final play-through found a problem with this element: its chosen component is contradicted for it."""
    async with db.acquire() as conn, conn.transaction():
        rows = await conn.fetch(
            "UPDATE retrieval_log SET outcome = 'contradicted', outcome_rule = $3 WHERE build_id = $1 AND element = $2 "
            "AND chosen IS NOT NULL AND outcome IS NULL RETURNING kind, query, chosen", build_id, element, rule)
        for r in rows:
            await conn.execute("UPDATE kit_components SET contradicted = contradicted + 1 WHERE ref = $1", r["chosen"])
            await _pair(conn, r["kind"], phrase(r["query"]), r["chosen"], "contradicted")


async def verified(build_id: int, names: list[str]) -> None:
    """The gift passed verification and was packaged: every chosen component not contradicted is verified for its
    element; a leakage-checked phrase of the element becomes an alias of the component."""
    async with db.acquire() as conn, conn.transaction():
        rows = await conn.fetch(
            "UPDATE retrieval_log SET outcome = 'verified' WHERE build_id = $1 AND chosen IS NOT NULL "
            "AND outcome IS NULL RETURNING kind, query, chosen", build_id)
        for r in rows:
            p = phrase(r["query"])
            if not leak_free(p, names):
                continue
            await _pair(conn, r["kind"], p, r["chosen"], "verified")
            aliases = await conn.fetchval("SELECT aliases FROM kit_components WHERE ref = $1", r["chosen"])
            if aliases is not None and p not in aliases and len(aliases) < MAX_ALIASES:
                await conn.execute("UPDATE kit_components SET aliases = $2 WHERE ref = $1", r["chosen"], [*aliases, p])


async def _pair(conn, kind: str, p: str, ref: str, column: str) -> None:
    if not p:
        return
    await conn.execute(
        f"INSERT INTO kit_pair_stats (kind, phrase, ref, {column}) VALUES ($1, $2, $3, 1) "
        f"ON CONFLICT (kind, phrase, ref) DO UPDATE SET {column} = kit_pair_stats.{column} + 1", kind, p, ref)


# ---- using it -------------------------------------------------------------------------------------------------------

def prior(verified_uses: int, contradicted_n: int) -> float:
    return (verified_uses + PRIOR_A) / (verified_uses + contradicted_n + PRIOR_A + PRIOR_B)


def adjust(scores: list[tuple[str, float]], kind: str, query: str, stats: dict, pairs: dict, k: int) -> list[tuple[str, float]]:
    """Reranked (ref, score) pairs, nudged by the track record and the pair memory, with one exploration slot.
    stats: ref -> {verified_uses, contradicted, shown}; pairs: (kind, phrase, ref) -> contradicted count."""
    p = phrase(query)
    nudged = []
    for ref, sc in scores:
        st = stats.get(ref, {})
        sc += PRIOR_WEIGHT * (prior(st.get("verified_uses", 0), st.get("contradicted", 0)) - 0.5) * 2
        sc -= min(PAIR_CAP, PAIR_PENALTY * pairs.get((kind, p, ref), 0))
        nudged.append((ref, sc))
    ranked = sorted(nudged, key=lambda x: -x[1])
    top, rest = ranked[:k], ranked[k:]
    if rest and k > 1:                 # exploration: the least-shown of the rest, if it is a plausible match at all
        best_rest = min(rest, key=lambda x: (stats.get(x[0], {}).get("shown", 0), -x[1]))
        if best_rest[1] > top[-1][1] - 3.0 and stats.get(best_rest[0], {}).get("shown", 0) < \
                min(stats.get(r, {}).get("shown", 0) for r, _ in top):
            top = top[:-1] + [best_rest]
    return top


async def load() -> tuple[dict, dict]:
    stats = {r["ref"]: dict(r) for r in await db.fetch(
        "SELECT ref, verified_uses, contradicted, shown FROM kit_components")}
    pairs = {(r["kind"], r["phrase"], r["ref"]): r["contradicted"] for r in await db.fetch(
        "SELECT kind, phrase, ref, contradicted FROM kit_pair_stats WHERE contradicted > 0")}
    return stats, pairs
