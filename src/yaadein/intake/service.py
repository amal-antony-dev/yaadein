"""Intake: apply one sender action to one gift.

Every action runs as short transactions; a model call NEVER holds a database connection or lock:

    tx1  lock the gift (NOWAIT) -> refuse if busy / duplicate / stale -> validate
         - steps without a model call (done, captions, photos, avoid ...) finish right here
         - steps with a model call set a short "busy" lease and commit
    ...  model call, no connection held
    tx2  re-lock -> check the lease is still ours -> save answer, facts, next prompt, events -> clear the lease

Nothing from a model step is written until tx2, so a failed or crashed model call leaves the gift exactly as it was
(the lease expires on its own) and the sender can simply retry, even with the same idempotency key.
"""

import logging
from dataclasses import dataclass
from uuid import UUID, uuid4

import asyncpg

from yaadein.core import harness
from yaadein.core.db.pool import acquire
from yaadein.core.db.repo import Q
from yaadein.core.events import add_event
from yaadein.core.gifts import ActionRejected, Busy, lock_gift
from yaadein.core.schemas import actions as A
from yaadein.core.schemas import events as E
from yaadein.concepts import service as concepts
from yaadein.intake import interviewer
from yaadein.intake.machine import EXTRA_TOPICS, IntakeState, Pending, Snapshot
from yaadein.intake.texts import texts
from yaadein.intake.topics import topics_for

log = logging.getLogger(__name__)
MAX_PHOTOS = 15
LEASE_SECONDS = 180   # longer than the worst-case interviewer turn (3 attempts incl. rate-limit waits)


@dataclass
class ModelStep:
    """Everything a model step needs, gathered in tx1 and applied in tx2."""
    state: IntakeState
    snap: Snapshot
    basics: dict
    new_answer: dict | None = None        # inserted in tx2
    save_basics: A.Basics | None = None   # saved in tx2


def basics_of(gift: asyncpg.Record) -> dict:
    return {k: gift[k] for k in ("sender_name", "recipient_name", "nickname", "relationship", "occasion", "language")}


async def load_snapshot(conn: asyncpg.Connection, gift: asyncpg.Record, state: IntakeState) -> Snapshot:
    rows = await conn.fetch(Q.list_answers, gift["id"])
    answers = [dict(r) for r in rows if r["slot"] != "avoid"]
    seq_of = {r["id"]: r["seq"] for r in rows}
    facts = [{"slot": f["slot"], "specific": f["specific"], "emotional": f["emotional"],
              "answer_seq": seq_of.get(f["answer_id"]), "label": f["label"]}
             for f in await conn.fetch(Q.list_facts, gift["id"])]
    return Snapshot(state=state, topics=topics_for(gift["relationship"], gift["occasion"]),
                    answers=answers, facts=facts)


# ---------- entry point ----------

async def apply_action(gift_id: UUID, key: str, action: A.Action) -> bool:
    """Apply one action. Returns True if it was a duplicate (already applied). Raises ActionRejected / Busy /
    llm.LLMError / DBBusy. Harness signals for the step are written when it ends (DESIGN.md §8)."""
    async with harness.collecting(gift_id):
        try:
            duplicate = await _apply_action(gift_id, key, action)
        except ActionRejected as e:
            harness.record("intake", "rejected", rule=_reason(e), action=action.type)
            raise
        except Busy:
            harness.record("intake", "busy", action=action.type)
            raise
        if not duplicate:
            harness.confirm()
        return duplicate


def _reason(e: Exception) -> str:
    text = str(e).lower()
    return "stale_prompt" if "already answered" in text else "wrong_step" if "not expected" in text else "other"


async def _apply_action(gift_id: UUID, key: str, action: A.Action) -> bool:
    async with acquire() as conn, conn.transaction():                       # ---- tx1
        gift = await lock_gift(conn, gift_id)
        if await conn.fetchval(Q.idempotency_key_used, gift_id, key):
            return True
        if gift["stage"] != "intake":
            raise ActionRejected("This gift has moved past the interview.")
        state = IntakeState.from_json(gift["machine"])
        _check_prompt(state, action)
        step = await _prepare(conn, gift, state, action)
        if step is None:   # finished without a model call
            await conn.execute(Q.claim_idempotency_key, gift_id, key)
            return False
        token = uuid4()
        await conn.execute(Q.set_busy, gift_id, token, float(LEASE_SECONDS))

    try:                                                                    # ---- model, no connection held
        turn = await interviewer.next_turn(step.basics, step.snap)
    except BaseException:
        async with acquire() as conn:
            await conn.execute(Q.clear_busy, gift_id, token)
        raise

    async with acquire() as conn, conn.transaction():                       # ---- tx2
        gift = await conn.fetchrow(Q.load_gift_for_update, gift_id)
        if gift["busy_token"] != token:   # our lease expired and another step took over
            raise Busy("That took too long. Please try again.")
        await _apply_model_step(conn, gift, step, turn)
        await conn.execute(Q.claim_idempotency_key, gift_id, key)
        await conn.execute(Q.clear_busy, gift_id, token)
    return False


def _check_prompt(state: IntakeState, action: A.Action) -> None:
    """Actions that answer a prompt must name it: a late or double answer can't land on the next question."""
    prompt_id = getattr(action, "prompt_id", None)
    if prompt_id is None:
        return
    if state.pending is None or prompt_id != state.pending.id:
        raise ActionRejected("That question was already answered.")


def _need(state: IntakeState, phase: str) -> None:
    if state.phase != phase:
        raise ActionRejected(f"Not expected right now (current step: {state.phase}).")


# ---------- tx1: validate, and finish the steps that need no model ----------

async def _prepare(conn, gift: asyncpg.Record, state: IntakeState, action: A.Action) -> ModelStep | None:
    gid = gift["id"]
    match action:
        case A.Basics():
            _need(state, "basics")
            state.phase = "interview"
            basics = action.model_dump(exclude={"type"})
            snap = Snapshot(state=state, topics=topics_for(action.relationship, action.occasion), answers=[], facts=[])
            return ModelStep(state=state, snap=snap, basics=basics, save_basics=action)

        case A.Answer() | A.Skip():
            _need(state, "interview")
            p = state.pending
            skipped = isinstance(action, A.Skip)
            text = "(skipped)" if skipped else action.text
            snap = await load_snapshot(conn, gift, state)
            new = {"id": None, "seq": await conn.fetchval(Q.next_answer_seq, gid), "slot": p.slot, "move": p.move,
                   "question": p.text, "options": p.options, "answer": text,
                   "tapped": not skipped and action.tapped and text in p.options, "skipped": skipped}
            snap.answers.append(new)
            harness.record("intake", "skip" if skipped else "answer", rule=p.slot, on_success=True,
                           move=p.move, tapped=new["tapped"], chars=0 if skipped else len(text))
            return ModelStep(state=state, snap=snap, basics=basics_of(gift), new_answer=new)

        case A.Checkpoint() if action.choice == "more":
            _need(state, "checkpoint")
            state.checkpoint = "more"
            state.topic_limit = len(state.topics) + EXTRA_TOPICS
            harness.record("intake", "checkpoint", rule="more", on_success=True, topics=len(state.topics))
            state.phase = "interview"
            return ModelStep(state=state, snap=await load_snapshot(conn, gift, state), basics=basics_of(gift))

        case A.Checkpoint():   # "ideas"
            _need(state, "checkpoint")
            state.checkpoint = "ideas"
            harness.record("intake", "checkpoint", rule="ideas", on_success=True, topics=len(state.topics))
            await _end_interview(conn, gift, state, await load_snapshot(conn, gift, state))

        case A.Done():
            _need(state, "interview")
            harness.record("intake", "done_early", rule=state.pending.slot if state.pending else None,
                           on_success=True, topics=len(state.topics))
            await _end_interview(conn, gift, state, await load_snapshot(conn, gift, state))

        case A.Caption():
            if state.phase not in ("photos", "avoid"):
                raise ActionRejected("Photos can be captioned after the interview.")
            await _caption(conn, gid, action)
            harness.record("intake", "caption", rule="linked" if action.linked_answer_seq is not None else "typed",
                           on_success=True, has_text=bool(action.text))

        case A.PhotosDone():
            _need(state, "photos")
            harness.record("intake", "photos", on_success=True, count=await conn.fetchval(Q.count_photos, gid))
            q, opts = texts(gift["language"])["avoid"]
            state.phase = "avoid"
            state.pending = Pending(kind="avoid", text=q, options=opts, slot="avoid", move="avoid")
            await _emit_pending(conn, gid, state.pending)

        case A.Avoid():
            _need(state, "avoid")
            p = state.pending
            tapped = action.tapped and action.text in p.options
            harness.record("intake", "avoid", rule="tapped" if tapped else "typed", on_success=True,
                           option=p.options.index(action.text) if tapped else None)
            row = await _insert_answer(conn, gid, p, action.text, tapped, skipped=False)
            # kept verbatim: it's an instruction for the later stages, not a memory
            await conn.execute(Q.insert_fact, gid, row["id"], None, "avoid", action.text, False, False)
            state.phase, state.pending = "done", None
            await conn.execute(Q.save_machine, gid, state.to_json(), "concepts")
            await add_event(conn, gid, E.INTAKE_DONE, {})
            await concepts.start(conn, gid, gift["language"])   # same transaction: the next stage opens at once
            return None

    await conn.execute(Q.save_machine, gid, state.to_json(), "intake")
    return None


# ---------- tx2: apply a model step ----------

async def _apply_model_step(conn, gift: asyncpg.Record, step: ModelStep, turn: interviewer.Turn) -> None:
    gid, state, snap = gift["id"], step.state, step.snap
    if b := step.save_basics:
        await conn.execute(Q.save_basics, gid, b.sender_name, b.recipient_name, b.nickname, b.relationship,
                           b.occasion, b.language)
    if new := step.new_answer:
        p = state.pending
        row = await _insert_answer(conn, gid, p, new["answer"], new["tapped"], new["skipped"])
        new["id"], new["seq"] = row["id"], row["seq"]
    await _save_facts(conn, gid, snap, turn)

    language = step.basics["language"]
    if snap.checkpoint_due(turn.move):
        q, opts = texts(language)["checkpoint"]
        state.phase = "checkpoint"
        state.pending = Pending(kind="checkpoint", text=q, options=opts, slot="checkpoint", move="checkpoint")
        await _emit_pending(conn, gid, state.pending)
    elif turn.move == "finish":
        await add_event(conn, gid, E.MESSAGE, {"text": turn.question})
        await _end_interview(conn, {**dict(gift), "language": language}, state, snap)
    else:
        snap.apply_move(turn.move, turn.target_slot)
        state.pending = Pending(kind="question", text=turn.question, options=turn.options,
                                slot=turn.target_slot, move=turn.move)
        await _emit_pending(conn, gid, state.pending)
    await conn.execute(Q.save_machine, gid, state.to_json(), "intake")


async def _insert_answer(conn, gid: UUID, p: Pending, text: str, tapped: bool, skipped: bool) -> asyncpg.Record:
    seq = await conn.fetchval(Q.next_answer_seq, gid)
    return await conn.fetchrow(Q.insert_answer, gid, seq, p.slot, p.move, p.text, p.options, text, tapped, skipped)


async def _save_facts(conn, gid: UUID, snap: Snapshot, turn: interviewer.Turn) -> None:
    """Facts from the last answer (also added to the in-memory snapshot, so coverage sees them).
    Skipped if that answer already has facts (e.g. regenerating after "share more")."""
    if not snap.answers:
        return
    last = snap.answers[-1]
    if last["skipped"] or any(f["answer_seq"] == last["seq"] for f in snap.facts):
        return
    for f in turn.facts:
        slot = f.slot if f.slot in snap.topics.slots else last["slot"]
        specific, emotional = f.specific and not last["tapped"], f.emotional and not last["tapped"]
        await conn.execute(Q.insert_fact, gid, last["id"], None, slot, f.label, specific, emotional)
        snap.facts.append({"slot": slot, "specific": specific, "emotional": emotional,
                           "answer_seq": last["seq"], "label": f.label})


async def _end_interview(conn, gift, state: IntakeState, snap: Snapshot) -> None:
    snap.close_interview()
    state.phase, state.pending = "photos", None
    await add_event(conn, gift["id"], E.PHOTOS_PROMPT, photos_prompt(gift, snap))


def photos_prompt(gift, snap: Snapshot) -> dict:
    """The photo step's prompt, with one label per memory the sender told (to link photos to)."""
    labels: dict[int, str] = {}
    for f in snap.facts:
        if f["answer_seq"] is not None and (f["specific"] or f["emotional"]):
            labels.setdefault(f["answer_seq"], f["label"])
    return {"text": texts(gift["language"])["photos"], "max": MAX_PHOTOS,
            "memories": [{"seq": s, "label": label} for s, label in labels.items()]}


async def _emit_pending(conn, gid: UUID, p: Pending) -> None:
    await add_event(conn, gid, E.QUESTION, {"prompt_id": p.id, "kind": p.kind, "text": p.text,
                                            "options": p.options, "slot": p.slot})


async def _caption(conn, gid: UUID, action: A.Caption) -> None:
    answer_id, label = None, action.text
    if action.linked_answer_seq is not None:
        row = await conn.fetchrow("SELECT id, answer FROM answers WHERE gift_id = $1 AND seq = $2 AND slot <> 'avoid'",
                                  gid, action.linked_answer_seq)
        if row is None:
            raise ActionRejected("That memory doesn't exist.")
        answer_id = row["id"]
        label = label or row["answer"][:200]
    if not await conn.fetchval(Q.set_caption, action.photo_id, gid, action.text or None, answer_id):
        raise ActionRejected("That photo doesn't exist.")
    await conn.execute(Q.delete_upload_facts, action.photo_id)
    if label:
        await conn.execute(Q.insert_fact, gid, answer_id, action.photo_id, "photo", label, bool(action.text), False)
    await add_event(conn, gid, E.PHOTO_CAPTIONED, {"photo_id": str(action.photo_id), "caption": action.text,
                                                   "linked_answer_seq": action.linked_answer_seq})
