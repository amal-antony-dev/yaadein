"""Concept worker: a separate process that generates rounds of ideas and applies the sender's tweaks.

    uv run python -m yaadein.concepts.worker

Scale it by running more of these. Each job is safe to run again: a stale job (the gift moved on) does nothing,
and slots already generated for a round are skipped.
"""

import asyncio
import logging

import asyncpg

from yaadein.concepts import generator
from yaadein.concepts.brief import load_brief
from yaadein.concepts.machine import ConceptState
from yaadein.concepts.schemas import Concept
from yaadein.concepts.service import GENERATE, REFINE, ask, concept_json, save, texts
from yaadein.core import bus, harness, llm
from yaadein.core.db.pool import acquire
from yaadein.core.db.repo import Q
from yaadein.core.events import add_event
from yaadein.core.schemas import events as E

log = logging.getLogger(__name__)
SLOTS = [0, 1, 2]


async def _state(conn, gift_id) -> tuple[asyncpg.Record, ConceptState]:
    gift = await conn.fetchrow(Q.lock_gift_wait, gift_id)
    return gift, ConceptState.from_json(gift["concepts_machine"])


async def handle_generate(job: asyncpg.Record) -> None:
    async with harness.collecting(job["gift_id"]):
        await _generate(job)
        harness.confirm()


async def handle_refine(job: asyncpg.Record) -> None:
    async with harness.collecting(job["gift_id"]):
        await _refine(job)
        harness.confirm()


async def _generate(job: asyncpg.Record) -> None:
    gift_id, round_ = job["gift_id"], job["payload"]["round"]
    async with acquire() as conn:
        gift = await conn.fetchrow(Q.load_gift, gift_id)
        state = ConceptState.from_json(gift["concepts_machine"])
        if state.phase != "generating" or state.round != round_:
            log.info("generate job %s is stale; skipping", job["id"])
            return
        done = {r["slot"] for r in await conn.fetch(Q.round_slots, gift_id, round_)}
        brief = await load_brief(conn, gift_id)

    errors, t0 = [], asyncio.get_running_loop().time()
    async for slot, result in generator.generate_round(brief, state.target, state.vibe, [s for s in SLOTS if s not in done]):
        if isinstance(result, Exception):
            errors.append(result)
            continue
        async with acquire() as conn, conn.transaction():   # each card lands (and is shown) as soon as it's ready
            _, now = await _state(conn, gift_id)
            if now.phase != "generating" or now.round != round_:
                return
            if slot in {r["slot"] for r in await conn.fetch(Q.round_slots, gift_id, round_)}:
                continue
            row = await conn.fetchrow(Q.insert_concept, gift_id, round_, slot, 1, None, result.concept.structure,
                                      result.concept.model_dump(), result.checks_json(), None, "proposed")
            await add_event(conn, gift_id, E.CONCEPT_READY, {"concept": concept_json(row)})

    async with acquire() as conn, conn.transaction():
        gift, now = await _state(conn, gift_id)
        if now.phase != "generating" or now.round != round_:
            return
        cards = len(await conn.fetch(Q.round_slots, gift_id, round_))
        harness.record("concepts", "round", rule="ok" if cards == len(SLOTS) else "partial" if cards else "empty",
                       cards=cards, errors=len(errors), seconds=round(asyncio.get_running_loop().time() - t0, 1),
                       attempt=job["attempts"])
        if not cards:
            raise llm.LLMError(f"no concept could be generated ({len(errors)} errors)")   # retried by the queue
        now.phase = "presenting"
        await save(conn, gift_id, now)
        await add_event(conn, gift_id, E.CONCEPTS_READY, {"round": round_, "text": texts(gift["language"])["ready"]})


async def _refine(job: asyncpg.Record) -> None:
    gift_id, concept_id = job["gift_id"], job["payload"]["concept_id"]
    async with acquire() as conn:
        gift = await conn.fetchrow(Q.load_gift, gift_id)
        state = ConceptState.from_json(gift["concepts_machine"])
        if not state.working or state.chosen_id != concept_id or not state.request:
            log.info("refine job %s is stale; skipping", job["id"])
            return
        current = await conn.fetchrow(Q.get_concept, concept_id, gift_id)
        brief = await load_brief(conn, gift_id)
        earlier = [r["feedback"] for r in await conn.fetch(Q.lineage, gift_id, current["round"], current["slot"])
                   if r["feedback"] and r["version"] <= current["version"]]

    refinement, checked = await generator.refine(brief, Concept.model_validate(current["data"]), state.request,
                                                 state.target, earlier)

    async with acquire() as conn, conn.transaction():
        _, now = await _state(conn, gift_id)
        if not now.working or now.chosen_id != concept_id:
            return
        request = now.request
        now.working, now.request = False, None
        if checked is None:   # the request conflicts: explain instead of applying
            await add_event(conn, gift_id, E.CONCEPT_CONFLICT, {"concept_id": concept_id,
                                                                "message": refinement.conflict})
        else:
            await conn.execute(Q.supersede_lineage, gift_id, current["round"], current["slot"])
            row = await conn.fetchrow(Q.insert_concept, gift_id, current["round"], current["slot"],
                                      current["version"] + 1, concept_id, current["structure"],
                                      checked.concept.model_dump(), checked.checks_json(), request, "chosen")
            now.chosen_id, now.refinements = row["id"], now.refinements + 1
            await add_event(conn, gift_id, E.CONCEPT_UPDATED, {"concept": concept_json(row),
                                                               "change_summary": refinement.change_summary})
        await save(conn, gift_id, now)


async def handle_failed(job: asyncpg.Record) -> None:
    """A job gave up after its retries: put the gift back where the sender can try again, and say so."""
    async with harness.collecting(job["gift_id"]):
        harness.record("concepts", "job_failed", rule=job["kind"], attempts=job["attempts"])
        await _failed(job)


async def _failed(job: asyncpg.Record) -> None:
    async with acquire() as conn, conn.transaction():
        gift, state = await _state(conn, job["gift_id"])
        t = texts(gift["language"])
        if job["kind"] == GENERATE and state.phase == "generating" and state.round == job["payload"]["round"]:
            if await conn.fetch(Q.round_slots, job["gift_id"], state.round):
                state.phase = "presenting"   # some cards made it: show those
                await add_event(conn, job["gift_id"], E.CONCEPTS_READY, {"round": state.round, "text": t["ready"]})
            else:
                state.round -= 1
                state.phase = "vibe"
                await add_event(conn, job["gift_id"], E.ERROR, {"message": t["failed_generate"]})
                await ask(conn, job["gift_id"], state, "vibe", gift["language"])
        elif job["kind"] == REFINE and state.working:
            state.working, state.request = False, None
            await add_event(conn, job["gift_id"], E.ERROR, {"message": t["failed_refine"]})
        await save(conn, job["gift_id"], state, gift["stage"])


def worker(concurrency: int = 4) -> bus.Worker:
    return bus.Worker(kinds={GENERATE: handle_generate, REFINE: handle_refine}, on_failed=handle_failed,
                      concurrency=concurrency)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    asyncio.run(worker().run())
