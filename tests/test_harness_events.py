"""Harness signals: recorded when they should be, dropped when a step fails, and never holding personal content."""

import json
import uuid

import pytest
from test_concepts import fakes, to_presenting, run_worker, concepts_snap  # noqa: F401  (fixture + helpers)
from test_intake_api import BASICS, act, fake_turn, pending

from yaadein.core import harness, llm
from yaadein.core.db import pool as db
from yaadein.core.llm import LLMResult
from yaadein.intake import interviewer
from yaadein.intake.machine import IntakeState, Snapshot
from yaadein.intake.topics import topics_for

REAL_NEXT_TURN = interviewer.next_turn   # captured before the fake-model fixtures replace it
SECRET = "Chennai Mail murukku Varkala"   # sender words that must never appear in an event


async def events(gid=None, kind=None):
    rows = await db.fetch("SELECT stage, kind, rule, model, details FROM harness_events "
                          "WHERE ($1::uuid IS NULL OR gift_id = $1) AND ($2::text IS NULL OR kind = $2) ORDER BY id",
                          uuid.UUID(gid) if gid else None, kind)
    return [dict(r) for r in rows]


async def test_intake_answers_and_skips_are_recorded_without_their_text(client):
    gid = (await client.post("/gifts")).json()["gift_id"]
    await act(client, gid, BASICS)
    p = await pending(client, gid)
    await act(client, gid, {"type": "answer", "prompt_id": p["id"], "text": f"We met on the {SECRET} train"})
    p = await pending(client, gid)
    await act(client, gid, {"type": "skip", "prompt_id": p["id"]})
    kinds = [e["kind"] for e in await events(gid)]
    assert "answer" in kinds and "skip" in kinds   # (turn events come from the real interviewer, tested below)
    answer = (await events(gid, "answer"))[0]
    assert answer["rule"] and answer["details"]["chars"] > 0
    assert all(word not in json.dumps(e, default=str) for e in await events(gid) for word in SECRET.split())


async def test_a_failed_step_keeps_its_problem_signals_but_not_its_sender_signal(client, monkeypatch):
    gid = (await client.post("/gifts")).json()["gift_id"]
    await act(client, gid, BASICS)
    p = await pending(client, gid)

    async def down(basics, snap):
        harness.record("intake", "regenerate", rule="we_word")   # what happened before the failure
        raise llm.LLMBusy("rate limit")
    monkeypatch.setattr(interviewer, "next_turn", down)
    r = await act(client, gid, {"type": "answer", "prompt_id": p["id"], "text": "On a train"})
    assert r.status_code == 503
    assert not await events(gid, "answer")            # the answer wasn't saved, so it isn't counted
    assert await events(gid, "regenerate")             # but the problem is


async def test_stale_answer_is_recorded_as_rejected(client):
    gid = (await client.post("/gifts")).json()["gift_id"]
    await act(client, gid, BASICS)
    p = await pending(client, gid)
    await act(client, gid, {"type": "answer", "prompt_id": p["id"], "text": "Option A", "tapped": True})
    await act(client, gid, {"type": "answer", "prompt_id": p["id"], "text": "Option B", "tapped": True})
    assert (await events(gid, "rejected"))[0]["rule"] == "stale_prompt"


async def test_interviewer_regenerations_are_recorded_by_rule(database, monkeypatch):
    replies = iter([
        '{"facts":[],"move":"new_topic","target_slot":"how_met","question":"How did we meet?","options":["a","b"],"reason":""}',
        '{"facts":[],"move":"new_topic","target_slot":"how_met","question":"How did you two meet?","options":["a","b"],"reason":""}',
    ])

    async def fake_llm(model, system, messages, schema, **kw):
        return LLMResult(raw=next(replies), seconds=0.0)
    monkeypatch.setattr(llm, "complete_json", fake_llm)
    monkeypatch.setattr(interviewer, "next_turn", REAL_NEXT_TURN)
    snap = Snapshot(IntakeState(phase="interview"), topics_for("Partner", "Birthday"), [], [])
    async with harness.collecting(None):
        turn = await REAL_NEXT_TURN({**BASICS, "language": "English"}, snap)
    assert turn.question == "How did you two meet?"
    regen = await events(kind="regenerate")
    assert [e["rule"] for e in regen] == ["we_word"]
    assert (await events(kind="turn"))[-1]["details"]["attempts"] == 2


async def test_concept_choices_and_tweaks_are_recorded(client):
    gid = await to_presenting(client)
    first = (await concepts_snap(client, gid))["cards"][0]
    await act(client, gid, {"type": "choose", "concept_id": first["id"]})
    await act(client, gid, {"type": "feedback", "concept_id": first["id"], "text": "Calmer", "tapped": True})
    await run_worker()
    c = await concepts_snap(client, gid)
    await act(client, gid, {"type": "feedback", "concept_id": c["chosen_id"], "text": f"add the {SECRET} part"})
    await run_worker()
    c = await concepts_snap(client, gid)
    await act(client, gid, {"type": "accept", "concept_id": c["chosen_id"]})
    tweaks = [e["rule"] for e in await events(gid, "tweak")]
    assert tweaks == ["Calmer", "free_text"]           # chip labels are ours; free text is never stored
    assert (await events(gid, "chosen"))[0]["rule"] in ("journey", "explore", "grows")
    assert await events(gid, "accept") and (await events(gid, "round"))[0]["rule"] == "ok"
    assert all(word not in json.dumps(e, default=str) for e in await events(gid) for word in SECRET.split())


def test_an_event_recorded_outside_a_collecting_block_is_reported_once(caplog, monkeypatch):
    from yaadein.core import harness
    monkeypatch.setattr(harness, "_warned", set())
    with caplog.at_level("WARNING", logger="yaadein.core.harness"):
        harness.record("builder", "repair", rule="x")
        harness.record("builder", "repair", rule="y")
    assert [r.getMessage() for r in caplog.records if "not saved" in r.getMessage()].__len__() == 1
