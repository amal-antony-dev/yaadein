"""Eval: the WHOLE builder on one fictional brief, through the production orchestrator, exactly as a build job runs
it: design -> match -> build_components (Authors) -> script -> texts -> verify -> package, then publishing (the
publish job's go_live, without the live smoke test). FICTIONAL inputs only.

    uv run python evals/runners/full_build.py <persona> [--concept N]

The brief comes from evals/briefs/<persona>.json; its accepted concept from evals/concepts/<persona>.json, generated
once by the production concept stage (plan strategy) if missing, then kept as a fixed input.
A build that pauses for a component (an environment, or a touched object no Author could build) is reported as
such: that is the honest M3b outcome.
Output in evals/results/<timestamp>-full-<persona>/ (git-ignored): report.md, screenshots, the package.
"""

import argparse
import asyncio
import json
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "src"))

from yaadein.builder import design as D  # noqa: E402
from yaadein.builder import letter as L  # noqa: E402
from yaadein.builder import match as M  # noqa: E402
from yaadein.builder import orchestrator as O  # noqa: E402
from yaadein.concepts import generator  # noqa: E402
from yaadein.concepts.brief import build_brief  # noqa: E402
from yaadein.concepts.schemas import Concept  # noqa: E402
from yaadein.core import storage  # noqa: E402
from yaadein.core.db import pool as db  # noqa: E402
from yaadein.core.db.repo import Q  # noqa: E402
from yaadein.deployer import publish as pub  # noqa: E402


async def concepts_for(persona: str, brief) -> dict:
    path = ROOT / "evals" / "concepts" / f"{persona}.json"
    if path.exists():
        return json.loads(path.read_text())
    cards = []
    async for slot, result in generator.generate_round(brief, "both", None, [0, 1, 2], strategy="plan"):
        if not isinstance(result, Exception):
            cards.append((slot, result))
    if not cards:                                 # never keep an empty set as a fixed input
        raise SystemExit(f"no concepts for {persona} (the concept models were unavailable); nothing saved")
    cards.sort(key=lambda c: (not c[1].clean, c[0]))
    data = {"note": f"FICTIONAL concepts generated for the fictional {persona} brief (evals/briefs) by the concept "
                    f"stage on {datetime.now():%Y-%m-%d} (plan strategy). Fixed inputs for builder evals.",
            "brief": persona, "target": "both", "vibe": None,
            "concepts": [c.concept.model_dump() for _, c in cards],
            "clean": [c.clean for _, c in cards]}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    return data


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("persona")
    ap.add_argument("--concept", type=int, default=0)
    a = ap.parse_args()
    raw = json.loads((ROOT / "evals" / "briefs" / f"{a.persona}.json").read_text())
    brief = build_brief(raw["basics"], raw["answers"], raw["facts"])
    out = ROOT / "evals" / "results" / f"{datetime.now():%Y%m%d-%H%M}-full-{a.persona}"
    out.mkdir(parents=True)

    async def fake_load_brief(conn, gift_id):   # the fictional brief instead of intake tables
        return brief
    for mod in (D, M, L):
        mod.load_brief = fake_load_brief

    await db.open_pool()
    t0 = time.monotonic()
    try:
        data = await concepts_for(a.persona, brief)
        concept = Concept.model_validate(data["concepts"][a.concept])
        async with db.acquire() as conn:
            gift_id = await conn.fetchval(Q.create_gift, f"eval-{a.persona}-{time.time()}", {})
            b = raw["basics"]
            await conn.execute(Q.save_basics, gift_id, b["sender_name"], b["recipient_name"], b["nickname"],
                               b["relationship"], b["occasion"], b["language"])
            await conn.execute("UPDATE gifts SET concepts_machine = $2 WHERE id = $1", gift_id,
                               {"target": data.get("target") or "both", "vibe": data.get("vibe")})
            row = await conn.fetchrow(Q.insert_concept, gift_id, 1, 0, 1, None, concept.structure,
                                      concept.model_dump(), {}, None, "accepted")
            await conn.execute(Q.set_gift_stage, gift_id, "building")
            build = await O.start(conn, gift_id, row["id"])
        print(f"gift {gift_id} build {build['id']}: \"{concept.title}\" ({len(concept.scenes)} scenes)", flush=True)
        status = None
        for tries in range(6):            # like the job queue: a model or network outage -> run again, it resumes
            try:
                status = await O.run(build["id"])
                break
            except Exception as e:        # noqa: BLE001
                print(f"run {tries + 1} stopped ({type(e).__name__}: {str(e)[:160]}); resuming in 60s", flush=True)
                await db.execute("UPDATE builds SET locked_by = NULL, locked_until = NULL WHERE id = $1", build["id"])
                await asyncio.sleep(60)
        final = await db.fetchrow(Q.get_build, build["id"])
        steps = await db.fetch("SELECT step, key, attempt, ok, model, tokens, seconds, issues FROM build_steps "
                               "WHERE build_id = $1 ORDER BY id", build["id"])
        authored = await db.fetch("SELECT component, kind, attempt, model, passed, reason, judge, screenshots "
                                  "FROM author_attempts WHERE build_id = $1 ORDER BY component, attempt", build["id"])
        published = None
        if status == "ready":
            from yaadein.builder.state import BuildState
            st = BuildState.model_validate(final["state"])
            async with db.acquire() as conn:
                code, edit_key = await pub.register(conn, title=f"A gift for {b['nickname']}", gift_id=gift_id,
                                                    lock=pub.Lock("question", ["the answer"], "A question only they know"))
            await pub.go_live(code, storage.local_path(st.package), base_url=None)
            published = code
            shutil.copytree(storage.local_path(st.package), out / "package", ignore=shutil.ignore_patterns("player"))
    finally:
        await db.close_pool()

    from yaadein.builder.state import BuildState
    st = BuildState.model_validate(final["state"])
    lines = [f"# Full build: {a.persona}, \"{concept.title}\"", "",
             f"**{status}** ({final['status']}, step {final['step']}){': ' + final['reason'] if final['reason'] else ''}",
             f"time {time.monotonic() - t0:.0f}s; model calls {st.budget.calls}; tokens {st.budget.tokens}",
             f"published: {published}" if published else "", "", "## Steps (model attempts)"]
    by = {}
    for s in steps:
        by.setdefault(s["step"], []).append(s)
    for step, rows in by.items():
        lines.append(f"- {step}: {len(rows)} attempts, {sum(not r['ok'] for r in rows)} failed checks, "
                     f"models {sorted({r['model'] for r in rows})}")
    lines += ["", "## Components"]
    for name, c in sorted(st.components.items()):
        tries = [r for r in authored if r["component"] == name]
        lines.append(f"- {name} ({c.brief.kind}): {c.status}" + (f" -> {c.ref}" if c.ref else "")
                     + f"; {len(tries)} Author attempts" + (f"; last: {tries[-1]['reason'][:200]}" if tries and not tries[-1]["passed"] and tries[-1]["reason"] else ""))
        for r in tries:
            for key in r["screenshots"]:
                dest = out / "author" / f"{name}-{r['attempt']}-{Path(key).name}"
                dest.parent.mkdir(exist_ok=True)
                shutil.copy(storage.local_path(key), dest)
    if st.report:
        lines += ["", f"## Verify: {'ok' if st.report.ok else 'BLOCKED'}",
                  *[f"- {f.path} {f.rule}: {f.message}" for f in st.report.findings]]
        for key in st.report.screenshots:
            dest = out / "screens" / Path(key).name
            dest.parent.mkdir(exist_ok=True)
            shutil.copy(storage.local_path(key), dest)
    eds = (st.texts.manifest or {}).get("editables", {}) if st.texts else {}
    if "letter" in eds:
        lines += ["", "## The letter", "", eds["letter"]["value"], "", eds["signoff"]["value"]]
    (out / "report.md").write_text("\n".join(lines) + "\n")
    (out / "state.json").write_text(json.dumps(final["state"], ensure_ascii=False, indent=1))
    print("\n".join(lines))
    print(f"\nresults: {out}")


if __name__ == "__main__":
    asyncio.run(main())
