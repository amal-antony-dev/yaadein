"""Intake over the API with a real database and a fake interviewer: ordering, retries, busy, failures."""

import asyncio
import uuid

import pytest

from yaadein.core import llm
from yaadein.core.db import pool as db
from yaadein.intake import interviewer
from yaadein.intake.interviewer import Turn, TurnFact

BASICS = {"type": "basics", "sender_name": "Rohan", "recipient_name": "Kavya", "nickname": "Kavu",
          "relationship": "Partner", "occasion": "Birthday", "language": "English"}


async def fake_turn(basics, snap) -> Turn:
    """Deterministic stand-in for the model: follows the machine's allowed moves."""
    allowed = snap.allowed_moves()
    facts = []
    if snap.answers and not snap.answers[-1]["skipped"]:
        last = snap.answers[-1]
        facts = [TurnFact(slot=last["slot"], label=last["answer"][:40],
                          specific="detail" in last["answer"], emotional="love" in last["answer"])]
    if allowed == ["finish"]:
        return Turn(facts=facts, move="finish", target_slot="none", question="Thank you!", options=[], reason="")
    if "follow_up" in allowed and snap.answers and snap.answers[-1]["tapped"]:
        cur = snap.current.slot
        return Turn(facts=facts, move="follow_up", target_slot=cur, question=f"Tell me more about {cur} #{len(snap.answers)}",
                    options=[], reason="")
    slot = snap.unused_slots()[0]
    return Turn(facts=facts, move="new_topic", target_slot=slot, question=f"What about {slot}?",
                options=["Option A", "Option B"], reason="")


@pytest.fixture(autouse=True)
def no_real_model(monkeypatch):
    monkeypatch.setattr(interviewer, "next_turn", fake_turn)


async def start(client) -> str:
    gid = (await client.post("/gifts")).json()["gift_id"]
    r = await act(client, gid, BASICS)
    assert r.status_code == 200, r.text
    return gid


async def act(client, gid, action, key=None):
    return await client.post(f"/gifts/{gid}/actions",
                             json={"idempotency_key": key or uuid.uuid4().hex, "action": action})


async def pending(client, gid) -> dict:
    return (await client.get(f"/gifts/{gid}")).json()["pending"]


async def answer_count(gid) -> int:
    return await db.fetchval("SELECT count(*) FROM answers WHERE gift_id = $1", uuid.UUID(gid))


async def test_full_interview_reaches_concepts(client):
    gid = await start(client)
    replies = iter(["We met on a train, detail: the Chennai Mail", "I love her courage",
                    "A detail: Varkala at sunset", "I love her laugh", "detail: Sunday coffee", "love"] * 3)
    for _ in range(30):
        p = await pending(client, gid)
        if p is None:
            break
        if p["kind"] == "checkpoint":
            r = await act(client, gid, {"type": "checkpoint", "prompt_id": p["id"], "choice": "ideas"})
        else:
            r = await act(client, gid, {"type": "answer", "prompt_id": p["id"], "text": next(replies)})
        assert r.status_code == 200, r.text
    snap = (await client.get(f"/gifts/{gid}")).json()
    assert snap["phase"] == "photos"
    assert (await act(client, gid, {"type": "photos_done"})).status_code == 200
    p = await pending(client, gid)
    assert p["kind"] == "avoid"
    r = await act(client, gid, {"type": "avoid", "prompt_id": p["id"], "text": "No, everything is fine", "tapped": True})
    assert r.status_code == 200
    snap = (await client.get(f"/gifts/{gid}")).json()
    assert snap["stage"] == "concepts" and snap["phase"] == "done"


async def test_same_key_twice_applies_once(client):
    gid = await start(client)
    p = await pending(client, gid)
    action = {"type": "answer", "prompt_id": p["id"], "text": "On a train"}
    first, second = await act(client, gid, action, key="k-123456"), await act(client, gid, action, key="k-123456")
    assert first.json() == {"ok": True, "duplicate": False}
    assert second.json() == {"ok": True, "duplicate": True}
    assert await answer_count(gid) == 1


async def test_second_tap_on_same_question_is_rejected(client):
    gid = await start(client)
    p = await pending(client, gid)
    assert (await act(client, gid, {"type": "answer", "prompt_id": p["id"], "text": "Option A", "tapped": True})).status_code == 200
    late = await act(client, gid, {"type": "answer", "prompt_id": p["id"], "text": "Option B", "tapped": True})
    assert late.status_code == 409 and "already answered" in late.json()["detail"]
    assert await answer_count(gid) == 1   # the late tap did NOT become the answer to the next question


async def test_busy_while_model_runs_and_no_connection_held(client, monkeypatch):
    gid = await start(client)
    entered, release = asyncio.Event(), asyncio.Event()

    async def slow_turn(basics, snap):
        entered.set()
        await release.wait()
        return await fake_turn(basics, snap)

    monkeypatch.setattr(interviewer, "next_turn", slow_turn)
    p = await pending(client, gid)
    first = asyncio.create_task(act(client, gid, {"type": "answer", "prompt_id": p["id"], "text": "On a train"}))
    await asyncio.wait_for(entered.wait(), 5)

    in_use = db.pool().get_size() - db.pool().get_idle_size()
    assert in_use == 0, f"{in_use} DB connection(s) held during the model call"

    other = await act(client, gid, {"type": "skip", "prompt_id": p["id"]})
    assert other.status_code == 409 and "Still working" in other.json()["detail"]

    release.set()
    assert (await first).status_code == 200
    assert await answer_count(gid) == 1


async def test_model_failure_leaves_no_trace_and_retry_works(client, monkeypatch):
    gid = await start(client)
    p = await pending(client, gid)

    async def failing(basics, snap):
        raise llm.LLMBusy("rate limit reached")

    monkeypatch.setattr(interviewer, "next_turn", failing)
    action = {"type": "answer", "prompt_id": p["id"], "text": "On a train"}
    r = await act(client, gid, action, key="retry-key-1")
    assert r.status_code == 503 and r.headers["retry-after"]
    assert await answer_count(gid) == 0
    assert await db.fetchval("SELECT busy_token FROM gifts WHERE id = $1", uuid.UUID(gid)) is None

    monkeypatch.setattr(interviewer, "next_turn", fake_turn)
    r = await act(client, gid, action, key="retry-key-1")   # same key: still allowed, nothing was applied
    assert r.json() == {"ok": True, "duplicate": False}
    assert await answer_count(gid) == 1


async def test_expired_lease_is_ignored(client):
    gid = await start(client)
    await db.fetchval("UPDATE gifts SET busy_token = gen_random_uuid(), busy_until = now() - interval '1 minute' "
                      "WHERE id = $1 RETURNING 1", uuid.UUID(gid))
    p = await pending(client, gid)
    assert (await act(client, gid, {"type": "answer", "prompt_id": p["id"], "text": "On a train"})).status_code == 200


async def test_other_browser_cannot_see_gift(client):
    gid = await start(client)
    client.cookies.clear()
    assert (await client.get(f"/gifts/{gid}")).status_code == 404
