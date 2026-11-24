"""Round strategies (parallel / sequential / plan) with fake model calls: no DB, no external API."""

import json
from pathlib import Path

import pytest

from yaadein.concepts import generator as g
from yaadein.concepts.brief import build_brief
from yaadein.concepts.generator import Checked, Plan, PlannedConcept
from test_concepts import make_concept

BRIEFS = Path(__file__).parents[1] / "evals" / "briefs"


def brief(name="zoya-meher"):
    d = json.loads((BRIEFS / f"{name}.json").read_text())
    return build_brief(d["basics"], d["answers"], d["facts"])


def test_tapped_answers_are_never_peak_candidates():
    b = brief()
    assert not set(g._peak_candidates(b)) & b.tapped


def test_fallback_plan_gives_different_peaks():
    plan = g.fallback_plan(brief(), [0, 1, 2])
    peaks = [p.signature_answer for p in plan.concepts]
    assert len(set(peaks)) == 3


def test_plan_problems_catch_shared_peaks_and_bad_refs():
    b = brief()
    shared = Plan(concepts=[PlannedConcept(structure=s, signature_answer=1, lead_answers=[2], angle="")
                            for s in ("journey", "explore", "grows")])
    assert any("share" in p for p in g.plan_problems(shared, b, [0, 1, 2]))
    bad = Plan(concepts=[PlannedConcept(structure="journey", signature_answer=0, lead_answers=[99], angle="")])
    problems = g.plan_problems(bad, b, [0])
    assert any("isn't a usable, typed" in p for p in problems) and any("don't exist" in p for p in problems)


async def collect(gen):
    return [x async for x in gen]


async def test_sequential_tells_each_concept_about_the_earlier_ones(monkeypatch):
    seen = []

    async def fake(brief, structure, target, vibe, guidance="", signature=None, judge_model=None):
        seen.append((structure, guidance))
        return Checked(concept=make_concept(structure, title=f"T-{structure}"))

    monkeypatch.setattr(g, "generate_one", fake)
    out = await collect(g.generate_round(brief(), "both", None, [0, 1, 2], strategy="sequential"))
    assert [slot for slot, _ in out] == [0, 1, 2]
    assert seen[0][1] == ""
    assert "T-journey" in seen[1][1] and "T-journey" in seen[2][1] and "T-explore" in seen[2][1]


async def test_plan_strategy_passes_each_concept_its_own_peak(monkeypatch):
    got = {}

    async def fake_plan(brief, target, vibe, slots):
        return Plan(concepts=[PlannedConcept(structure=s, signature_answer=n, lead_answers=[], angle=a)
                              for s, n, a in (("journey", 1, "a1"), ("explore", 2, "a2"), ("grows", 4, "a3"))])

    async def fake(brief, structure, target, vibe, guidance="", signature=None, judge_model=None):
        got[structure] = signature
        return Checked(concept=make_concept(structure))

    monkeypatch.setattr(g, "make_plan", fake_plan)
    monkeypatch.setattr(g, "generate_one", fake)
    await collect(g.generate_round(brief(), "both", None, [0, 1, 2], strategy="plan"))
    assert got == {"journey": 1, "explore": 2, "grows": 4}


async def test_check_flags_a_signature_scene_off_plan(monkeypatch):
    async def no_inventions(brief, concept, model=None):
        return []
    monkeypatch.setattr(g, "judge", no_inventions)
    c = make_concept("journey")   # its signature scene uses answer [0]
    checked = await g.check(brief(), c, "both", signature=4)
    assert any("signature scene must be built on answer [4]" in i for i in checked.issues)


async def test_a_failed_judge_keeps_the_concept_marked_unchecked(monkeypatch):
    from yaadein.core import llm

    async def broken_judge(brief, concept, model=None):
        raise llm.LLMError("json_validate_failed")
    monkeypatch.setattr(g, "judge", broken_judge)
    checked = await g.check(brief(), make_concept("grows"), "both")
    assert checked.judged is False and checked.checks_json()["judged"] is False and checked.inventions == []


async def test_invalid_json_is_sent_back_for_correction_once(monkeypatch):
    from yaadein.core import llm
    from yaadein.core.llm import LLMResult
    from yaadein.concepts.schemas import Judgement
    replies = iter(['{"inventions": [{"scene": 0}]}', '{"inventions": []}'])   # first misses fields
    sent = []

    async def fake(model, system, messages, schema, **kw):
        sent.append(messages)
        return LLMResult(raw=next(replies), seconds=0.0)
    monkeypatch.setattr(llm, "complete_json", fake)
    parsed, _ = await g._call("sys", [{"role": "user", "content": "x"}], Judgement, 0.0, role="judge")
    assert parsed.inventions == [] and len(sent) == 2
    assert "claim" in sent[1][-1]["content"]   # the correction named the missing field
