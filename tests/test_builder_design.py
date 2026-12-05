"""The Director's design step (M3a slice 2), with a fake model: code checks hold the design to the concept (same
scenes, the signature moment, every on-screen line word for word, one interaction on an object), repairs carry the
precise issues, the fallback model is tried, and the result lands in the build state."""

import copy
import json
from pathlib import Path

import pytest

from yaadein.builder import design as D
from yaadein.builder import orchestrator as O
from yaadein.builder.state import BuildState
from yaadein.concepts.brief import build_brief
from yaadein.concepts.schemas import Concept
from yaadein.core import llm as llm_client
from yaadein.core.db.repo import Q
from yaadein.core.llm import LLMResult

EVALS = Path(__file__).parents[1] / "evals"
FIXED = json.loads((EVALS / "concepts" / "rohan-kavu.json").read_text())
CONCEPT = Concept.model_validate(FIXED["concepts"][0])          # "The Chennai Mail Promise" (fictional)


def valid_design(concept: Concept = CONCEPT) -> dict:
    scenes = []
    for i, cs in enumerate(concept.scenes):
        thing = f"object_{i}"
        scenes.append({
            "concept_scene": i,
            "setting": {"id": f"place_{i}", "what": "inside a quiet night train carriage", "time_of_day": "night",
                        "details": []},
            "objects": [{"id": thing, "what": "a small paper snack packet", "does": ["opens when tapped"]},
                        {"id": f"table_{i}", "what": "a small wooden table by the window", "does": []}],
            "effects": [{"id": f"glow_{i}", "what": "a soft warm glow that grows", "does": []}],
            "camera": "a slow push towards the thing",
            "interaction": {"target": thing, "gesture": "tap", "result": "it opens"},
            "lines": [{"text": t, "where": "screen_bottom", "when": "after the tap"} for t in cs.text_on_screen],
            "beat": "warmth", "signature": cs.signature, "transition_out": "a fade", "used_alternatives": [],
        })
    return {"theme": {"style": "low_poly", "palette": ["#14213d", "#fca311", "#f1e9da"], "lighting": "warm",
                      "font": "serif_soft", "music_mood": "soft piano"},
            "pacing": "slow and warm", "scenes": scenes, "ending": "a promise"}


def rules(d: dict) -> list[str]:
    return [i.rule for i in D.design_issues(D.GiftDesign.model_validate(d), CONCEPT)]


def test_a_faithful_design_passes():
    assert rules(valid_design()) == []


def test_curly_and_straight_quotes_are_the_same_line():
    d = valid_design()
    line = d["scenes"][0]["lines"][0]
    line["text"] = line["text"].replace("“", '"').replace("”", '"')
    assert rules(d) == []


@pytest.mark.parametrize("break_it, rule", [
    (lambda d: d["scenes"].pop(), "scene_count"),
    (lambda d: d["scenes"][1].update(concept_scene=2), "scene_order"),
    (lambda d: d["scenes"][0]["lines"].pop(), "line_missing"),
    (lambda d: d["scenes"][0]["lines"].append({"text": "A line nobody wrote", "where": "sky", "when": "start"}),
     "line_invented"),
    (lambda d: [s.update(signature=not s["signature"]) for s in d["scenes"][:2]], "signature"),
    (lambda d: d["scenes"][0]["interaction"].update(target="place_0"), "interaction_target"),
    (lambda d: d["scenes"][0]["lines"][0].update(where="the_moon"), "line_place"),
    (lambda d: d["scenes"][1]["objects"][0].update(id="object_0"), "duplicate_id"),
    (lambda d: d["scenes"][0]["objects"][0].update(id="Murukku Packet"), "element_id"),
    (lambda d: d["theme"].update(palette=["amber", "#fca311", "#f1e9da"]), "palette_hex"),
    (lambda d: d["scenes"][0]["objects"].extend({"id": f"extra_{k}", "what": "one more small thing here"}
                                                for k in range(6)), "too_many_objects"),
    (lambda d: d["scenes"][0]["objects"].pop(), "too_few_objects"),
    (lambda d: d["scenes"][0]["effects"][0].update(what="passing_lights"), "vague"),
    (lambda d: d.update(ending="Dear Kavu, " + "you are my everything. " * 30), "ending_too_long"),
])
def test_each_rule_is_caught(break_it, rule):
    d = valid_design()
    break_it(d)
    assert rule in rules(d)


# ---- the step, with a fake model ----------------------------------------------------------------------------------

BRIEF = build_brief(**{k: json.loads((EVALS / "briefs" / "rohan-kavu.json").read_text())[k]
                       for k in ("basics", "answers", "facts")})


class FakeModel:
    """Replies in order; records what it was asked."""

    def __init__(self, replies: list):
        self.replies, self.calls = list(replies), []

    async def __call__(self, model, system, messages, schema, **kw):
        self.calls.append({"model": model, "messages": copy.deepcopy(messages)})
        reply = self.replies.pop(0)
        return LLMResult(raw=reply if isinstance(reply, str) else json.dumps(reply), seconds=0.1, tokens=1000)


@pytest.fixture
async def build(database):
    async with database.acquire() as conn:
        gift_id = await conn.fetchval(Q.create_gift, "hash", {})
        concept = await conn.fetchrow(Q.insert_concept, gift_id, 1, 0, 1, None, "journey", CONCEPT.model_dump(), {},
                                      None, "accepted")
        row = await O.start(conn, gift_id, concept["id"])
    await database.execute("UPDATE builds SET locked_by = 'me' WHERE id = $1", row["id"])
    return O.StepContext(row["id"], BuildState.model_validate(row["state"]), owner="me")


async def test_a_broken_design_is_repaired_with_the_exact_issues(build, monkeypatch, database):
    broken = valid_design()
    broken["scenes"][0]["lines"].pop()
    fake = FakeModel([broken, valid_design()])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    design = await D.design_gift(build, BRIEF, CONCEPT, "both", None)
    assert len(design.scenes) == len(CONCEPT.scenes)
    repair = fake.calls[1]["messages"]
    assert repair[-2]["role"] == "assistant" and "word for word" in repair[-1]["content"]
    assert CONCEPT.scenes[0].text_on_screen[-1] in repair[-1]["content"]     # names the missing line exactly
    steps = await database.fetch(Q.list_build_steps, build.build_id)
    assert [(s["attempt"], s["ok"], s["key"]) for s in steps] == [(1, False, "gemini-3.6-flash"),
                                                                  (2, True, "gemini-3.6-flash")]


async def test_unreadable_json_is_a_schema_issue_and_gets_repaired(build, monkeypatch):
    fake = FakeModel(['{"theme": {}}', valid_design()])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await D.design_gift(build, BRIEF, CONCEPT, "both", None)
    assert "theme" in fake.calls[1]["messages"][-1]["content"]


async def test_the_fallback_model_gets_a_turn_then_the_build_fails(build, monkeypatch):
    bad = valid_design()
    bad["scenes"].pop()
    fake = FakeModel([bad] * 6)
    monkeypatch.setattr(llm_client, "complete_json", fake)
    with pytest.raises(O.BuildFailed, match="no valid design"):
        await D.design_gift(build, BRIEF, CONCEPT, "both", None)
    assert [c["model"] for c in fake.calls] == ["gemini-3.6-flash"] * 3 + ["gemini-3.1-flash-lite"] * 3


async def test_the_step_puts_the_design_into_the_build_state(build, monkeypatch, database):
    monkeypatch.setattr(llm_client, "complete_json", FakeModel([valid_design()]))
    await D.step(build)
    assert build.state.design["theme"]["style"] == "low_poly" and "scenes" not in build.state.design
    assert [s.index for s in build.state.scenes] == list(range(len(CONCEPT.scenes)))
    assert build.state.scenes[0].design["interaction"]["target"] == "object_0"
    await build.save()                                       # and the state still validates for saving
    saved = BuildState.model_validate((await database.fetchrow(Q.get_build, build.build_id))["state"])
    assert len(saved.scenes) == len(CONCEPT.scenes)


def test_the_prompt_carries_the_brief_and_concept_but_never_the_kit():
    system, user = D.prompt(BRIEF, CONCEPT, "both", None)
    assert "Chennai Mail" in user and "murukku" in user.lower()
    assert "kit:" not in system + user and "component" not in (system + user).lower()
    assert "This gift has NO photos" in system and "NO recorded voice" in system


def test_with_photos_the_director_is_told_how_to_show_them():
    from dataclasses import replace
    from uuid import uuid4
    system, _ = D.prompt(replace(BRIEF, photos={"P1": uuid4()}), CONCEPT, "both", None)
    assert '"photo": "P1"' in system and "NO photos" not in system
    assert "component" not in system.lower()          # the kit stays hidden from the Director


def _with_photo(design: D.GiftDesign, scene: int, photo: str | None, on_effect: bool = False) -> D.GiftDesign:
    d = design.model_copy(deep=True)
    if on_effect:
        d.scenes[scene].effects = [D.Element(id="fx_photo", what="a soft warm glow around the window", photo=photo)]
    else:
        d.scenes[scene].objects[0].photo = photo
    return d


def test_photo_rules():
    """Photos only on objects, only the sender's, once a scene, and every photo the concept's scene uses appears."""
    DESIGN = D.GiftDesign.model_validate(valid_design())
    concept = CONCEPT.model_copy(deep=True)
    concept.scenes[1].uses_photos = ["P1"]
    good = _with_photo(DESIGN, 1, "P1")
    assert D.design_issues(good, concept, {"P1"}) == []
    rules = lambda d, photos={"P1"}: [i.rule for i in D.design_issues(d, concept, photos)]  # noqa: E731
    assert rules(DESIGN) == ["photo_missing"]                             # the concept promised P1 in scene 2
    assert "unknown_photo" in rules(_with_photo(good, 0, "P9"))
    twice = _with_photo(good, 1, "P1")
    twice.scenes[1].objects[1].photo = "P1"
    assert "photo_twice" in rules(twice)
    assert "photo_on_effect" in rules(_with_photo(good, 0, "P1", on_effect=True))
    assert rules(DESIGN, set()) == []                                     # no photos uploaded: nothing to show


async def test_an_overloaded_model_falls_back_to_the_next(build, monkeypatch):
    from yaadein.core.llm import LLMBusy

    class Overloaded(FakeModel):
        async def __call__(self, model, *a, **kw):
            if model == "gemini-3.6-flash":
                self.calls.append({"model": model, "messages": []})
                raise LLMBusy("503 overloaded")
            return await super().__call__(model, *a, **kw)
    fake = Overloaded([valid_design()])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await D.design_gift(build, BRIEF, CONCEPT, "both", None)
    assert [c["model"] for c in fake.calls] == ["gemini-3.6-flash", "gemini-3.1-flash-lite"]


async def test_when_every_model_is_unavailable_the_job_retries_later(build, monkeypatch):
    from yaadein.core.llm import LLMBusy

    async def down(*a, **kw):
        raise LLMBusy("503 overloaded")
    monkeypatch.setattr(llm_client, "complete_json", down)
    with pytest.raises(LLMBusy):          # not BuildFailed: the queue retries the job, the build resumes at design
        await D.design_gift(build, BRIEF, CONCEPT, "both", None)


def test_glued_palette_colours_are_separated_by_code():
    d = valid_design()
    d["theme"]["palette"] = ["#1C252A唱#d9825b唱#5e9ca0唱#f4e3c8唱#fff8ed"]   # seen from a real model
    design = D.GiftDesign.model_validate(d)
    assert design.theme.palette == ["#1c252a", "#d9825b", "#5e9ca0", "#f4e3c8", "#fff8ed"]
    assert rules(d) == []


async def test_when_the_director_models_are_unavailable_other_models_stand_in(build, monkeypatch):
    calls = []

    async def model(model, *a, **k):
        calls.append(model)
        if model in ("gemini-3.6-flash", "gemini-3.1-flash-lite"):
            raise llm_client.LLMBusy("overloaded")
        return llm_client.LLMResult(raw=json.dumps(valid_design()), seconds=0.1, tokens=10)
    monkeypatch.setattr(llm_client, "complete_json", model)
    design = await D.design_gift(build, BRIEF, CONCEPT, "both", None)
    assert len(design.scenes) == len(CONCEPT.scenes) and calls[2] == "gemini-3.5-flash-lite"
