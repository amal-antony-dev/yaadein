"""Concept stage + job queue, with a real database and fake models (no external calls)."""

import uuid

import pytest
from test_intake_api import act, fake_turn

from yaadein.concepts import generator
from yaadein.concepts import worker as concept_worker
from yaadein.concepts.generator import Checked
from yaadein.concepts.schemas import Concept, Part, Refinement, Scene
from yaadein.core import bus, llm
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q
from yaadein.intake import interviewer

BASICS = {"type": "basics", "sender_name": "Rohan", "recipient_name": "Kavya", "nickname": "Kavu",
          "relationship": "Partner", "occasion": "Birthday", "language": "English"}


def make_concept(structure: str, title: str = "Idea") -> Concept:
    scenes = [Scene(title=f"S{i}", what_happens="...", interaction="tap", uses_answers=[0], uses_photos=[],
                    text_on_screen=["Happy birthday"], signature=(i == 2),
                    parts=[Part(element="sky", capability="night_sky", status="green", note="", alternative="")])
              for i in range(3)]
    return Concept(title=f"{title} ({structure})", structure=structure, emotional_core="warm", logline="...",
                   art_style="low_poly", palette=["#fff"], music_mood="soft", scenes=scenes)


async def fake_generate_one(brief, structure, target, vibe, *args, **kwargs):
    return Checked(concept=make_concept(structure))


async def fake_refine(brief, concept, request, target, earlier_requests=()):
    if "confetti" in request:
        return Refinement(conflict="Confetti doesn't fit a calm gift. Maybe soft lanterns?", change_summary="",
                          concept=concept), None
    new = concept.model_copy(update={"title": concept.title + " (calmer)"})
    return Refinement(conflict="", change_summary="Made it calmer", concept=new), Checked(concept=new)


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    monkeypatch.setattr(interviewer, "next_turn", fake_turn)
    monkeypatch.setattr(generator, "generate_one", fake_generate_one)
    monkeypatch.setattr(generator, "refine", fake_refine)

    async def code_plan(brief, target, vibe, slots):   # never call the real planner in tests
        return generator.fallback_plan(brief, slots)
    monkeypatch.setattr(generator, "make_plan", code_plan)
    monkeypatch.setattr(bus, "RETRY_BACKOFF", (0, 0, 0))


async def to_concepts(client) -> str:
    """Run intake to the end with the fake interviewer."""
    gid = (await client.post("/gifts")).json()["gift_id"]
    assert (await act(client, gid, BASICS)).status_code == 200
    for _ in range(30):
        snap = (await client.get(f"/gifts/{gid}")).json()
        p = snap["pending"]
        if snap["phase"] == "photos":
            await act(client, gid, {"type": "photos_done"})
            continue
        if snap["phase"] == "done":
            return gid
        if p["kind"] == "checkpoint":
            await act(client, gid, {"type": "checkpoint", "prompt_id": p["id"], "choice": "ideas"})
        elif p["kind"] == "avoid":
            await act(client, gid, {"type": "avoid", "prompt_id": p["id"], "text": "Nothing", "tapped": False})
        else:
            await act(client, gid, {"type": "answer", "prompt_id": p["id"], "text": "detail: I love her courage"})
    raise AssertionError("intake didn't finish")


async def concepts_snap(client, gid) -> dict:
    return (await client.get(f"/gifts/{gid}")).json()["concepts"]


async def run_worker():
    await concept_worker.worker().run_until_idle()


async def to_presenting(client) -> str:
    gid = await to_concepts(client)
    c = await concepts_snap(client, gid)
    assert c["phase"] == "target" and c["pending"]["kind"] == "target"
    assert (await act(client, gid, {"type": "target", "prompt_id": c["pending"]["id"], "choice": "both"})).status_code == 200
    c = await concepts_snap(client, gid)
    assert c["phase"] == "vibe"
    assert (await act(client, gid, {"type": "vibe", "prompt_id": c["pending"]["id"], "mood": "dreamy"})).status_code == 200
    assert (await concepts_snap(client, gid))["phase"] == "generating"
    await run_worker()
    return gid


async def event_types(gid) -> list[str]:
    return [r["type"] for r in await db.fetch("SELECT type FROM events WHERE gift_id = $1 ORDER BY seq", uuid.UUID(gid))]


async def test_round_generates_three_cards_then_presents(client):
    gid = await to_presenting(client)
    c = await concepts_snap(client, gid)
    assert c["phase"] == "presenting"
    assert sorted(card["structure"] for card in c["cards"]) == ["explore", "grows", "journey"]
    types = await event_types(gid)
    assert types.count("concept.ready") == 3 and types[-1] == "concepts.ready"


async def test_refine_creates_a_version_and_revert_goes_back(client):
    gid = await to_presenting(client)
    first = (await concepts_snap(client, gid))["cards"][0]
    assert (await act(client, gid, {"type": "choose", "concept_id": first["id"]})).status_code == 200
    r = await act(client, gid, {"type": "feedback", "concept_id": first["id"], "text": "Calmer", "tapped": True})
    assert r.status_code == 200
    busy = await act(client, gid, {"type": "feedback", "concept_id": first["id"], "text": "Shorter"})
    assert busy.status_code == 409   # one tweak at a time
    await run_worker()
    c = await concepts_snap(client, gid)
    assert [v["version"] for v in c["versions"]] == [1, 2]
    assert c["versions"][1]["status"] == "chosen" and c["versions"][0]["status"] == "superseded"
    assert c["versions"][1]["feedback"] == "Calmer" and c["chosen_id"] == c["versions"][1]["id"]

    assert (await act(client, gid, {"type": "revert", "concept_id": first["id"]})).status_code == 200
    c = await concepts_snap(client, gid)
    assert c["chosen_id"] == first["id"] and [v["status"] for v in c["versions"]] == ["chosen", "superseded"]


async def test_conflicting_tweak_is_explained_not_applied(client):
    gid = await to_presenting(client)
    first = (await concepts_snap(client, gid))["cards"][0]
    await act(client, gid, {"type": "choose", "concept_id": first["id"]})
    await act(client, gid, {"type": "feedback", "concept_id": first["id"], "text": "add confetti cannons"})
    await run_worker()
    c = await concepts_snap(client, gid)
    assert len(c["versions"]) == 1 and not c["working"]
    assert "concept.conflict" in await event_types(gid)


async def test_accept_moves_to_building_and_queues_build(client):
    gid = await to_presenting(client)
    first = (await concepts_snap(client, gid))["cards"][0]
    await act(client, gid, {"type": "choose", "concept_id": first["id"]})
    stale = await act(client, gid, {"type": "accept", "concept_id": first["id"] + 999})
    assert stale.status_code == 409
    assert (await act(client, gid, {"type": "accept", "concept_id": first["id"]})).status_code == 200
    snap = (await client.get(f"/gifts/{gid}")).json()
    assert snap["stage"] == "building" and snap["concepts"]["phase"] == "accepted"
    job = await db.fetchrow("SELECT kind, status, payload FROM jobs WHERE gift_id = $1 AND kind = 'build'", uuid.UUID(gid))
    assert job["status"] == "queued" and job["payload"] == {"concept_id": first["id"]}


async def test_more_ideas_is_limited(client):
    gid = await to_presenting(client)
    for _ in range(2):
        assert (await act(client, gid, {"type": "more_ideas"})).status_code == 200
        await run_worker()
    assert (await concepts_snap(client, gid))["round"] == 3
    assert (await act(client, gid, {"type": "more_ideas"})).status_code == 409


async def test_one_failed_slot_still_presents_the_others(client, monkeypatch):
    async def flaky(brief, structure, target, vibe, *args, **kwargs):
        if structure == "explore":
            raise llm.LLMError("boom")
        return Checked(concept=make_concept(structure))
    monkeypatch.setattr(generator, "generate_one", flaky)
    gid = await to_presenting(client)
    c = await concepts_snap(client, gid)
    assert c["phase"] == "presenting" and len(c["cards"]) == 2


async def test_generation_that_keeps_failing_returns_to_vibe(client, monkeypatch):
    async def broken(brief, structure, target, vibe, *args, **kwargs):
        raise llm.LLMBusy("rate limit")
    monkeypatch.setattr(generator, "generate_one", broken)
    gid = await to_concepts(client)
    c = await concepts_snap(client, gid)
    await act(client, gid, {"type": "target", "prompt_id": c["pending"]["id"], "choice": "both"})
    c = await concepts_snap(client, gid)
    await act(client, gid, {"type": "vibe", "prompt_id": c["pending"]["id"], "mood": "auto"})
    for _ in range(4):   # 3 attempts, then on_failed
        await run_worker()
    job = await db.fetchrow("SELECT status, attempts FROM jobs WHERE gift_id = $1", uuid.UUID(gid))
    assert job["status"] == "failed" and job["attempts"] == 3
    c = await concepts_snap(client, gid)
    assert c["phase"] == "vibe" and c["round"] == 0 and c["pending"]["kind"] == "vibe"
    assert "error" in await event_types(gid)


async def test_two_workers_never_claim_the_same_job(database, client):
    gid = await to_concepts(client)
    async with db.acquire() as conn:
        await bus.enqueue(conn, "test.kind", uuid.UUID(gid), {})
    a = await db.fetchrow(Q.claim_job, ["test.kind"], "worker-a", 60.0)
    b = await db.fetchrow(Q.claim_job, ["test.kind"], "worker-b", 60.0)
    assert a is not None and b is None


async def test_expired_lease_is_claimed_again(database, client):
    gid = await to_concepts(client)
    async with db.acquire() as conn:
        await bus.enqueue(conn, "test.kind", uuid.UUID(gid), {})
    first = await db.fetchrow(Q.claim_job, ["test.kind"], "dead-worker", 60.0)
    await db.execute("UPDATE jobs SET locked_until = now() - interval '1 second' WHERE id = $1", first["id"])
    again = await db.fetchrow(Q.claim_job, ["test.kind"], "live-worker", 60.0)
    assert again["id"] == first["id"] and again["attempts"] == 2 and again["locked_by"] == "live-worker"
