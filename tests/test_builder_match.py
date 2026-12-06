"""The Matcher (M3a slice 2b), with a fake model: verdicts are held to the kit (real components of the right kind,
valid parameters), the touched object is always a real prop, briefs carry no personal names and merge across
scenes, and the build waits for components built by hand, then carries on."""

import json

import pytest

from yaadein.builder import match as M
from yaadein.builder import orchestrator as O
from yaadein.builder.design import GiftDesign
from yaadein.builder.state import BuildState, ComponentBrief, ComponentState, SceneState
from yaadein.core import llm as llm_client
from yaadein.core.db.repo import Q
from yaadein.core.llm import LLMResult
from test_builder_design import CONCEPT, FakeModel, valid_design

NAMES = ["Rohan", "Kavya", "Kavu"]
DESIGN = GiftDesign.model_validate(valid_design())
SCENE = DESIGN.scenes[0]          # setting place_0, objects object_0 (touched) + table_0, effect glow_0


def brief(name="snack_box", what="A small paper snack packet that tears open at the top when tapped") -> dict:
    return {"name": name, "what": what, "params": {"label": "what is printed on it"}, "animations": ["open"],
            "sits_on": "a small table top"}


def verdicts(**override) -> dict:
    v = {
        "place_0": {"element": "place_0", "verdict": "fits", "component": "kit:env/train_interior@2",
                    "params": {"time": "night", "rain_on_window": True}},
        "object_0": {"element": "object_0", "verdict": "fits", "component": "kit:prop/snack_packet@1",
                     "params": {"label": "murukku"}},
        "table_0": {"element": "table_0", "verdict": "part_of_setting"},
        "glow_0": {"element": "glow_0", "verdict": "fits", "component": "kit:fx/glow_grow@1", "params": {"color": "warm"}},
        "camera": {"element": "camera", "verdict": "fits", "component": "kit:cam/slow_push@1", "params": {}},
    }
    for k, val in override.items():
        v[k] = {**v[k], **val} if val is not None else None
    return {"verdicts": [x for x in v.values() if x is not None]}


def rules(m: dict, scene=SCENE) -> list[str]:
    return [i.rule for i in M.match_issues(M.SceneMatch.model_validate(m), scene, NAMES)]


def test_a_correct_match_passes():
    assert rules(verdicts()) == []


@pytest.mark.parametrize("override, rule", [
    ({"glow_0": None}, "one_verdict_each"),
    ({"object_0": {"component": "kit:prop/teapot@1"}}, "unknown_component"),
    ({"object_0": {"component": "kit:env/balcony@1", "params": {}}}, "wrong_kind"),
    ({"place_0": {"params": {"time": "midnight"}}}, "bad_params"),
    ({"object_0": {"params": {"colour": "red"}}}, "bad_params"),
    ({"object_0": {"verdict": "part_of_setting", "component": None, "params": {}}}, "touched_object"),
    ({"camera": {"verdict": "part_of_setting", "component": None}}, "part_of_setting"),
    ({"place_0": {"verdict": "no", "component": None, "params": {}, "brief": brief("night_train")}}, "part_of_setting"),
    ({"object_0": {"verdict": "no", "component": None, "params": {}}}, "brief_missing"),
    ({"object_0": {"verdict": "no", "component": None, "params": {}, "brief": brief(what="a packet")}}, "brief_vague"),
    ({"object_0": {"verdict": "no", "component": None, "params": {},
                   "brief": brief(what="The murukku packet Kavu shared with Rohan on the train")}}, "personal_content"),
    ({"object_0": {"verdict": "almost", "params": {}, "brief": brief()}}, "missing_unsaid"),
])
def test_each_rule_is_caught(override, rule):
    assert rule in rules(verdicts(**override))


def test_names_are_matched_as_words_not_parts_of_words():
    # "Kavu" must not trip on an unrelated word that merely contains it
    b = brief(what="A small kavuncu-style paper packet that opens when tapped, printed in warm colours")
    assert "personal_content" not in rules(verdicts(object_0={"verdict": "no", "component": None, "params": {}, "brief": b}))


def test_the_same_need_in_two_scenes_becomes_one_brief():
    d = GiftDesign.model_validate(valid_design())
    lamp = {"verdict": "almost", "component": "kit:prop/desk_lamp@1", "missing": "a cool blue glow"}
    m0 = M.SceneMatch.model_validate(verdicts(object_0={**lamp, "params": {}, "brief": {
        **brief("lamp_cool"), "params": {"glow": "warm or cool blue"}, "animations": ["brighten"]}}))
    m1 = M.SceneMatch.model_validate({"verdicts": [
        {**v, "element": v["element"].replace("_0", "_1")} for v in verdicts(object_0={**lamp, "params": {}, "brief": {
            **brief("blue_lamp"), "params": {"flicker": "a gentle flicker"}, "animations": ["flicker"]}})["verdicts"]]})
    briefs = M.briefs_from([(0, m0), (1, m1)], d)
    assert list(briefs) == ["lamp_cool"]                         # one brief: both extend the same kit lamp
    b = briefs["lamp_cool"]
    assert b.base == "kit:prop/desk_lamp@1" and b.used_in == [0, 1] and b.kind == "prop" and b.style == "low_poly"
    assert set(b.params) == {"glow", "flicker"} and b.animations == ["brighten", "flicker"]
    assert "a cool blue glow" in b.what


def test_cards_show_what_matters_and_hide_framing_spots():
    c = M.card(M.kit.catalogue()["kit:env/cliff_viewpoint@1"])
    assert c["ref"] == "kit:env/cliff_viewpoint@1" and "time" in c["params"]
    assert "cliff_edge" in c["spots"] and "cliff_edge.view" not in c["spots"]


def test_the_prompt_lists_every_element_and_marks_the_touched_one():
    _, user = M.prompt(SCENE, "low_poly")
    assert "object_0 (object) [THE RECIPIENT TOUCHES THIS]" in user and "camera (camera)" in user
    assert "kit:prop/snack_packet@1" in user and "kit:cam/orbit@1" in user


# ---- the steps ----------------------------------------------------------------------------------------------------

@pytest.fixture
async def designed(database):
    async with database.acquire() as conn:
        gift_id = await conn.fetchval(Q.create_gift, "hash", {})
        await conn.execute("UPDATE gifts SET sender_name = 'Rohan', recipient_name = 'Kavya', nickname = 'Kavu' "
                           "WHERE id = $1", gift_id)
        concept = await conn.fetchrow(Q.insert_concept, gift_id, 1, 0, 1, None, "journey", CONCEPT.model_dump(), {},
                                      None, "accepted")
        row = await O.start(conn, gift_id, concept["id"])
    await database.execute("UPDATE builds SET locked_by = 'me' WHERE id = $1", row["id"])
    ctx = O.StepContext(row["id"], BuildState.model_validate(row["state"]), owner="me")
    ctx.state.design = DESIGN.model_dump(exclude={"scenes"})
    ctx.state.scenes = [SceneState(index=i, design=s.model_dump()) for i, s in enumerate(DESIGN.scenes)]
    return ctx


def per_scene(scene_override: dict[int, dict]) -> list[dict]:
    out = []
    for i in range(len(DESIGN.scenes)):
        v = verdicts(**scene_override.get(i, {}))
        out.append({"verdicts": [{**x, "element": x["element"].replace("_0", f"_{i}")} for x in v["verdicts"]]})
    return out


async def test_the_step_matches_every_scene_and_writes_briefs(designed, monkeypatch):
    no_kolam = {"object_0": {"verdict": "no", "component": None, "params": {}, "brief": brief(
        "kolam", "A rice-flour kolam pattern drawn on the floor that draws itself line by line when held")}}
    monkeypatch.setattr(llm_client, "complete_json", FakeModel(per_scene({1: no_kolam, 3: no_kolam})))
    await M.step(designed)
    assert all(s.matches for s in designed.state.scenes)
    assert list(designed.state.components) == ["kolam"]
    assert designed.state.components["kolam"].brief.used_in == [1, 3]
    built_as = [v.get("build") for s in designed.state.scenes for v in s.matches if v["element"].startswith("object_")]
    assert built_as == [None, "kolam", None, "kolam"]            # each verdict knows its component

    with pytest.raises(O.Pause, match="1 component.*kolam"):
        await M.build_components(designed)
    assert designed.state.components["kolam"].status == "by_hand"


async def test_a_bad_verdict_is_repaired_and_a_hopeless_one_fails_the_build(designed, monkeypatch):
    bad = verdicts(object_0={"component": "kit:prop/teapot@1"})
    fake = FakeModel([bad, *per_scene({})])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await M.step(designed)
    assert "is not in the kit" in fake.calls[1]["messages"][-1]["content"]

    monkeypatch.setattr(llm_client, "complete_json", FakeModel([bad] * 3))
    with pytest.raises(O.BuildFailed, match="match: scene 0"):
        await M.step(designed)


async def test_components_built_by_hand_let_the_build_carry_on(designed):
    designed.state.components = {
        "snack": ComponentState(brief=ComponentBrief(id="snack", kind="prop", what="a snack packet that opens"),
                                status="done", ref="kit:prop/snack_packet@1"),
        "ghost": ComponentState(brief=ComponentBrief(id="ghost", kind="prop", what="a thing not built yet"),
                                status="done", ref="kit:prop/ghost@1")}
    with pytest.raises(O.Pause, match="ghost"):                 # claimed done, but not in the kit: still waiting
        await M.build_components(designed)
    assert designed.state.components["ghost"].findings[0].rule == "missing_ref"
    designed.state.components.pop("ghost")
    await M.build_components(designed)                          # everything exists: no pause


async def test_marking_a_hand_built_component_done_then_resuming(designed, capsys, database):
    from yaadein.builder import cli
    designed.state.components = {"kolam": ComponentState(brief=ComponentBrief(id="kolam", kind="prop",
                                                                              what="a kolam that draws itself"))}
    designed.state.step = "build_components"
    await designed.save("needs_component", "1 component(s) to build by hand: kolam")
    await database.execute("UPDATE builds SET locked_by = NULL, locked_until = NULL WHERE id = $1", designed.build_id)

    await cli.done(designed.build_id, "kolam", "kit:prop/kolam@1")
    assert "isn't in the kit yet" in capsys.readouterr().out              # not built yet: refused
    await cli.done(designed.build_id, "kolam", "kit:prop/snack_packet@1")  # (standing in for the built one)
    assert "All built" in capsys.readouterr().out
    state = BuildState.model_validate((await database.fetchrow(Q.get_build, designed.build_id))["state"])
    assert state.components["kolam"].status == "done" and state.components["kolam"].ref == "kit:prop/snack_packet@1"
    assert await O.resume(designed.build_id) is True


def test_environment_cards_say_what_the_place_shows():
    c = M.card(M.kit.catalogue()["kit:env/train_interior@2"])
    assert any("seats" in s for s in c["shows"])


async def test_later_scenes_see_the_briefs_planned_so_far(designed, monkeypatch):
    kolam = {"object_0": {"verdict": "no", "component": None, "params": {}, "brief": brief(
        "kolam", "A rice-flour kolam pattern drawn on the floor that draws itself line by line when held")}}
    fake = FakeModel(per_scene({0: kolam}))
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await M.step(designed)
    assert "(none yet)" in fake.calls[0]["messages"][0]["content"]
    assert "- kolam: A rice-flour kolam pattern" in fake.calls[1]["messages"][0]["content"]


def test_a_long_brief_name_gets_a_precise_correction():
    v = verdicts(object_0={"verdict": "no", "component": None, "params": {},
                           "brief": brief("promenade_railing_with_interactive_light_and_star")})
    issues = M.match_issues(M.SceneMatch.model_validate(v), SCENE, NAMES)
    msg = next(i.message for i in issues if i.rule == "brief_name")
    assert "49 characters" in msg and "promenade_railing_with" in msg


def test_asking_for_what_the_setting_already_shows_is_flagged():
    d = valid_design()
    d["scenes"][0]["objects"].append({"id": "cliff_edge", "what": "the rocky edge of the high cliff"})
    scene = GiftDesign.model_validate(d).scenes[0]
    v = verdicts(place_0={"component": "kit:env/cliff_viewpoint@1", "params": {"time": "sunset"}})
    v["verdicts"].append({"element": "cliff_edge", "verdict": "no", "brief": brief(
        "rocky_cliff_edge", "A low-poly rocky cliff edge with jagged stones and a slight slope")})
    issues = M.match_issues(M.SceneMatch.model_validate(v), scene, NAMES)
    assert any(i.rule == "check_shows" and "cliff edge" in i.message for i in issues)
    # the object the recipient touches is exempt: it has to be its own prop
    d["scenes"][0]["interaction"]["target"] = "cliff_edge"
    scene = GiftDesign.model_validate(d).scenes[0]
    issues = M.match_issues(M.SceneMatch.model_validate(v), scene, NAMES)
    assert not any(i.rule == "check_shows" for i in issues)


def test_near_identical_briefs_from_different_scenes_are_merged_by_code():
    """Seen from a real model: the same star described word for word, under two different names."""
    def b(id_, what, used, kind="fx"):
        return ComponentBrief(id=id_, kind=kind, what=what, used_in=[used])
    merged, alias = M._merge_near_duplicates({
        "glowing_star_particle": b("glowing_star_particle", "a small bright star particle that appears in the sky and glows softly", 1),
        "star_particle_3": b("star_particle_3", "a small bright star particle that appears in the sky and glows softly", 2),
        "sea_sparkles": b("sea_sparkles", "soft glowing sparkles that dance on the water surface", 2),
        "coupled_silhouettes": b("coupled_silhouettes", "faceless silhouettes of two people side by side holding hands", 2, "prop"),
        "coupled_silhouettes_prop": b("coupled_silhouettes_prop", "faceless silhouettes of two people side by side holding hands", 3, "prop"),
    })
    assert list(merged) == ["glowing_star_particle", "sea_sparkles", "coupled_silhouettes"]
    assert merged["glowing_star_particle"].used_in == [1, 2] and merged["coupled_silhouettes"].used_in == [2, 3]
    assert alias == {"star_particle_3": "glowing_star_particle", "coupled_silhouettes_prop": "coupled_silhouettes"}


def test_different_things_of_the_same_kind_stay_separate():
    a = ComponentBrief(id="paper_lantern", kind="prop", what="a small glowing paper lantern that floats upward when tapped")
    c = ComponentBrief(id="steel_tumblers", kind="prop", what="two steel filter coffee tumblers that clink together")
    assert len(M._merge_near_duplicates({"paper_lantern": a, "steel_tumblers": c})[0]) == 2


# ---- the visual fit check (M4) ------------------------------------------------------------------------------------

@pytest.fixture
def fit_check(monkeypatch, tmp_path):
    from yaadein.builder import verify as V
    from yaadein.builder.verifier import component_test as CT
    from yaadein.core.config import settings
    monkeypatch.setattr(settings(), "visual_fit_check", True)
    monkeypatch.setattr(V, "_player", tmp_path)

    async def render(gift, dist, out, kind, name, animated, surfaces=None):
        out.mkdir(parents=True, exist_ok=True)
        for f in ("before.png", "after.png"):
            (out / f).write_bytes(b"png")
        return CT.ComponentReport(before=out / "before.png", after=out / "after.png")
    monkeypatch.setattr(CT, "render", render)


def judged(monkeypatch, verdict):
    from test_builder_design import FakeModel
    monkeypatch.setattr(llm_client, "complete_json", FakeModel([verdict]))


async def test_a_fit_the_judge_rejects_becomes_a_new_version(fit_check, monkeypatch):
    judged(monkeypatch, {"looks_like_brief": False, "score": 2, "problems": ["it is a box, not a paper cone"]})
    m = await M.visual_fit(None, SCENE, M.SceneMatch.model_validate(verdicts()), "low_poly", NAMES)
    v = next(x for x in m.verdicts if x.element == "object_0")
    assert v.verdict == "almost" and "paper cone" in v.missing and v.component == "kit:prop/snack_packet@1"
    assert v.brief.name == "object_0" and "paper cone" in v.brief.what and "label" in v.brief.params


async def test_a_confirmed_fit_stays_and_names_never_reach_a_brief(fit_check, monkeypatch):
    judged(monkeypatch, {"looks_like_brief": True, "score": 4, "problems": []})
    m = await M.visual_fit(None, SCENE, M.SceneMatch.model_validate(verdicts()), "low_poly", NAMES)
    assert next(x for x in m.verdicts if x.element == "object_0").verdict == "fits"
    judged(monkeypatch, {"looks_like_brief": False, "score": 1, "problems": ["not Kavu's packet"]})
    m = await M.visual_fit(None, SCENE, M.SceneMatch.model_validate(verdicts()), "low_poly", NAMES)
    assert "Kavu" not in next(x for x in m.verdicts if x.element == "object_0").brief.what


async def test_the_visual_fit_check_is_off_by_default():
    m = M.SceneMatch.model_validate(verdicts())
    assert await M.visual_fit(None, SCENE, m, "low_poly", NAMES) is m


# ---- photos (M5) ---------------------------------------------------------------------------------------------------

def _photo_scene():
    s = SCENE.model_copy(deep=True)
    s.objects[0].photo = "P1"
    return s


def test_an_object_with_a_photo_must_fit_a_photo_component():
    scene = _photo_scene()
    frame = {"object_0": {"component": "kit:prop/photo_frame@1", "params": {"frame": "gold"}}}
    assert rules(verdicts(**frame), scene) == []                        # photo left out: code sets it
    assert rules(verdicts(), scene) == ["photo_component"]              # the snack packet can't show a photo
    assert rules(verdicts(object_0={"verdict": "no", "component": None, "params": {}, "brief": brief("print")}),
                 scene) == ["photo_component"]                          # the Author never makes photo components
    assert "photo_component" in rules(verdicts(**frame))              # ... and they are for photo objects only


def test_code_sets_the_photo_and_photo_components_are_always_candidates(monkeypatch):
    scene = _photo_scene()
    m = M.SceneMatch.model_validate(verdicts(object_0={"component": "kit:prop/polaroid@1", "params": {}}))
    M.set_photos(m, scene)
    assert next(v for v in m.verdicts if v.element == "object_0").params == {"photo": "p1"}
    assert "[shows one of the sender's photos]" in dict((e, w) for e, _, w in M.elements(scene))["object_0"]
    assert {c.ref for c in M.photo_components()} == {"kit:prop/photo_frame@1", "kit:prop/polaroid@1",
                                                     "kit:prop/floating_photo@1"}
