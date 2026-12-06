"""Variety across gifts (M5 slice 4): the Director sees how recent gifts looked (theme settings only) and is asked
once to change a look that repeats them; a second time it stands. A gift whose scenes all move the camera the same
way is flagged (advisory). FICTIONAL data only."""

import copy
import json

from test_builder_design import BRIEF, CONCEPT, FakeModel, build, valid_design  # noqa: F401 (fixture)
from yaadein.builder import design as D
from yaadein.builder import variety as V
from yaadein.core import llm as llm_client
from yaadein.core.db.repo import Q
from yaadein.core.schemas.scene import Script
from test_scene_validate import SCRIPT

LOW_WARM = V.Look("low_poly", "warm", "serif_soft", "#14213d")


def test_a_look_is_repeated_when_two_recent_gifts_share_it_or_one_has_nearly_the_same_background():
    other = V.Look("toon", "night", "rounded", "#101010")
    assert V.look_issues("low_poly", "warm", ["#ffffff"], [LOW_WARM, other]) == []           # once, other colours
    assert [i.rule for i in V.look_issues("low_poly", "warm", ["#15223e"], [LOW_WARM])] == ["look_repeated"]
    assert [i.rule for i in V.look_issues("low_poly", "warm", ["#ffffff"], [LOW_WARM, LOW_WARM])] == ["look_repeated"]
    assert V.look_issues("low_poly", "dusk", ["#14213d"], [LOW_WARM, LOW_WARM]) == []         # other light
    assert V.look_issues("paper_cut", "warm", ["#14213d"], [LOW_WARM, LOW_WARM]) == []        # other style


def test_the_prompt_shows_recent_looks_and_nothing_else():
    _, user = D.prompt(BRIEF, CONCEPT, "both", None, [LOW_WARM])
    assert "low_poly, warm light, serif_soft font, background #14213d" in user and "look different" in user
    _, user = D.prompt(BRIEF, CONCEPT, "both", None, [])
    assert "No recent gifts" in user


async def test_a_repeated_look_is_asked_about_once_then_it_stands(build, monkeypatch):
    fake = FakeModel([valid_design(), valid_design()])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    d = await D.design_gift(build, BRIEF, CONCEPT, "both", None, [LOW_WARM, LOW_WARM])
    assert d.theme.style == "low_poly" and len(fake.calls) == 2                  # kept on the second reply
    assert "already look like this" in fake.calls[1]["messages"][-1]["content"]


async def test_a_changed_look_passes(build, monkeypatch):
    changed = valid_design()
    changed["theme"].update(style="paper_cut", font="rounded")
    fake = FakeModel([valid_design(), changed])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    d = await D.design_gift(build, BRIEF, CONCEPT, "both", None, [LOW_WARM, LOW_WARM])
    assert d.theme.style == "paper_cut"


async def test_recent_looks_come_from_other_finished_gifts(build, database):
    async with database.acquire() as conn:
        other = await conn.fetchval(Q.create_gift, "hash2", {})
        concept = await conn.fetchval("SELECT id FROM concepts WHERE gift_id = $1", build.state.gift_id)
        theme = {"style": "toon", "palette": ["#101010", "#ffcc00", "#ffffff"], "lighting": "night", "font": "rounded"}
        for gift, status in [(other, "ready"), (build.state.gift_id, "failed")]:
            await conn.execute("INSERT INTO builds (gift_id, concept_id, status, step, state) VALUES ($1, $2, $3, "
                               "'done', $4)", gift, concept, status, {"design": {"theme": theme}})
    assert await V.recent_looks(build.state.gift_id) == [V.Look("toon", "night", "rounded", "#101010")]


def test_every_scene_moving_the_camera_the_same_way_is_flagged():
    script = copy.deepcopy(SCRIPT)
    for s in script["scenes"]:
        for c in s["timeline"]:
            if c["do"] == "camera":
                c["use"] = "kit:cam/dolly@1"
    assert [i.rule for i in V.same_camera(Script.model_validate(script))] == ["same_camera"]
    assert V.same_camera(Script.model_validate(SCRIPT)) == []
