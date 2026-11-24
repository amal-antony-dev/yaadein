"""Concept stage, quick transitions: run in the API inside one short transaction (no model calls).

Slow steps (generating a round, applying a tweak) are enqueued as jobs in the SAME transaction as the state change,
and the concept worker picks them up. Results reach the sender as events over SSE.
"""

import logging
from functools import lru_cache
from pathlib import Path
from uuid import UUID, uuid4

import asyncpg
import yaml

from yaadein.concepts.machine import MAX_REFINEMENTS, MAX_ROUNDS, ConceptState
from yaadein.core import bus, harness
from yaadein.core.db.pool import acquire
from yaadein.core.db.repo import Q
from yaadein.core.events import add_event
from yaadein.core.gifts import ActionRejected, Busy, lock_gift
from yaadein.core.schemas import actions as A
from yaadein.core.schemas import events as E

log = logging.getLogger(__name__)
GENERATE, REFINE, BUILD = "concepts.generate", "concepts.refine", "build"


@lru_cache
def _all_texts() -> dict:
    return yaml.safe_load((Path(__file__).parent / "texts.yaml").read_text())


def texts(language: str | None) -> dict:
    all_texts = _all_texts()
    return all_texts.get((language or "").strip().lower(), all_texts["english"])


def concept_json(row: asyncpg.Record) -> dict:
    data = row["data"]
    statuses = [p["status"] for s in data["scenes"] for p in s["parts"]]
    return {"id": row["id"], "round": row["round"], "slot": row["slot"], "version": row["version"],
            "parent_id": row["parent_id"], "status": row["status"], "feedback": row["feedback"],
            "structure": row["structure"], "concept": data,
            "feasibility": {k: statuses.count(k) for k in ("green", "yellow", "red")},
            "checks": row["checks"]}


async def save(conn, gift_id: UUID, state: ConceptState, stage: str = "concepts") -> None:
    await conn.execute(Q.save_concepts_machine, gift_id, state.to_json(), stage)


async def ask(conn, gift_id: UUID, state: ConceptState, kind: str, language: str | None) -> None:
    t = texts(language)
    state.prompt_id = uuid4().hex
    choices = t["target_options"] if kind == "target" else t["vibe_options"]
    await add_event(conn, gift_id, E.QUESTION, {"prompt_id": state.prompt_id, "kind": kind, "text": t[kind],
                                                "options": [c["label"] for c in choices], "choices": choices})


async def start(conn, gift_id: UUID, language: str | None) -> None:
    """Called when intake finishes (same transaction): open the concept stage with the target question."""
    state = ConceptState()
    await ask(conn, gift_id, state, "target", language)
    await save(conn, gift_id, state)


async def _start_round(conn, gift_id: UUID, state: ConceptState, language: str | None) -> None:
    state.round += 1
    state.phase, state.prompt_id = "generating", None
    await bus.enqueue(conn, GENERATE, gift_id, {"round": state.round})
    await add_event(conn, gift_id, E.CONCEPTS_GENERATING, {"round": state.round, "text": texts(language)["generating"]})


def _need(state: ConceptState, phase: str) -> None:
    if state.phase != phase:
        raise ActionRejected(f"Not expected right now (current step: {state.phase}).")


def _check_prompt(state: ConceptState, prompt_id: str) -> None:
    if prompt_id != state.prompt_id:
        raise ActionRejected("That question was already answered.")


async def apply_action(gift_id: UUID, key: str, action) -> bool:
    """Apply one concept-stage action. Returns True if it was a duplicate. Raises ActionRejected / Busy.
    Harness signals for the step are written when it ends (DESIGN.md §8)."""
    async with harness.collecting(gift_id):
        try:
            duplicate = await _apply_action(gift_id, key, action)
        except ActionRejected:
            harness.record("concepts", "rejected", action=action.type)
            raise
        except Busy:
            harness.record("concepts", "busy", action=action.type)
            raise
        if not duplicate:
            harness.confirm()
        return duplicate


async def _apply_action(gift_id: UUID, key: str, action) -> bool:
    async with acquire() as conn, conn.transaction():
        gift = await lock_gift(conn, gift_id)
        if await conn.fetchval(Q.idempotency_key_used, gift_id, key):
            return True
        if gift["stage"] != "concepts":
            raise ActionRejected("The gift isn't at the ideas step." if gift["stage"] == "intake"
                                 else "This gift's idea is already accepted.")
        state = ConceptState.from_json(gift["concepts_machine"])
        language = gift["language"]
        stage = await _dispatch(conn, gift_id, state, action, language)
        await save(conn, gift_id, state, stage)
        await conn.execute(Q.claim_idempotency_key, gift_id, key)
    return False


async def _dispatch(conn, gift_id: UUID, state: ConceptState, action, language) -> str:
    t = texts(language)
    match action:
        case A.Target():
            _need(state, "target")
            _check_prompt(state, action.prompt_id)
            state.target, state.phase = action.choice, "vibe"
            harness.record("concepts", "target", rule=action.choice, on_success=True)
            await ask(conn, gift_id, state, "vibe", language)

        case A.Vibe():
            _need(state, "vibe")
            _check_prompt(state, action.prompt_id)
            state.vibe = None if action.mood == "auto" else action.mood
            harness.record("concepts", "vibe", rule=action.mood, on_success=True)
            await _start_round(conn, gift_id, state, language)

        case A.MoreIdeas():
            _need(state, "presenting")
            if state.round >= MAX_ROUNDS:
                raise ActionRejected("You've seen all the ideas we can make for now. Pick one, and we'll shape it together.")
            harness.record("concepts", "more_ideas", on_success=True, round=state.round)
            await _start_round(conn, gift_id, state, language)

        case A.Choose():
            _need(state, "presenting")
            row = await conn.fetchrow(Q.get_concept, action.concept_id, gift_id)
            if row is None or row["round"] != state.round or row["status"] != "proposed":
                raise ActionRejected("That idea isn't available.")
            await conn.execute(Q.set_concept_status, row["id"], gift_id, "chosen")
            state.chosen_id, state.phase = row["id"], "refining"
            harness.record("concepts", "chosen", rule=row["structure"], on_success=True, slot=row["slot"],
                           round=row["round"], checks_clean=not (row["checks"].get("issues") or row["checks"].get("inventions")))
            row = await conn.fetchrow(Q.get_concept, row["id"], gift_id)
            await add_event(conn, gift_id, E.CONCEPT_CHOSEN, {"concept": concept_json(row), "tweaks": t["tweaks"]})

        case A.Feedback():
            _need(state, "refining")
            if state.working:
                raise Busy("Still updating the idea…")
            if action.concept_id != state.chosen_id:
                raise ActionRejected("That version isn't the current one.")
            if state.refinements >= MAX_REFINEMENTS:
                raise ActionRejected("That's as far as we can shape it here. Accept it, or go back to an earlier version.")
            state.working, state.request = True, action.text
            tapped = action.tapped and action.text in t["tweaks"]   # chip labels are ours; free text is never stored
            harness.record("concepts", "tweak", rule=action.text if tapped else "free_text", on_success=True,
                           refinement=state.refinements + 1)
            await bus.enqueue(conn, REFINE, gift_id, {"concept_id": state.chosen_id})
            await add_event(conn, gift_id, E.CONCEPT_REFINING, {"text": t["refining"]})

        case A.Revert():
            _need(state, "refining")
            if state.working:
                raise Busy("Still updating the idea…")
            current = await conn.fetchrow(Q.get_concept, state.chosen_id, gift_id)
            target = await conn.fetchrow(Q.get_concept, action.concept_id, gift_id)
            if target is None or (target["round"], target["slot"]) != (current["round"], current["slot"]):
                raise ActionRejected("That version isn't part of this idea.")
            await conn.execute(Q.supersede_lineage, gift_id, current["round"], current["slot"])
            await conn.execute(Q.set_concept_status, target["id"], gift_id, "chosen")
            state.chosen_id = target["id"]
            harness.record("concepts", "revert", on_success=True, to_version=target["version"],
                           from_version=current["version"])
            target = await conn.fetchrow(Q.get_concept, target["id"], gift_id)
            await add_event(conn, gift_id, E.CONCEPT_CHOSEN, {"concept": concept_json(target), "tweaks": t["tweaks"]})

        case A.Accept():
            _need(state, "refining")
            if state.working:
                raise Busy("Still updating the idea…")
            if action.concept_id != state.chosen_id:
                raise ActionRejected("That version isn't the current one.")
            await conn.execute(Q.set_concept_status, state.chosen_id, gift_id, "accepted")
            state.phase = "accepted"
            harness.record("concepts", "accept", on_success=True, refinements=state.refinements, round=state.round)
            await bus.enqueue(conn, BUILD, gift_id, {"concept_id": state.chosen_id})
            await add_event(conn, gift_id, E.CONCEPT_ACCEPTED, {"concept_id": state.chosen_id, "text": t["accepted"]})
            return "building"

        case _:
            raise ActionRejected("Not expected right now.")
    return "concepts"
