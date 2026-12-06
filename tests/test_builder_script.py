"""The Script step (M3a slice 3), with a fake model: the Director's model-facing answer converts to a real scene
(typed parameters), the hand-written train scene passes every check, each broken rule is caught precisely, matched
and hand-built components are required, finished scenes survive a resume, and the lines start the manifest."""

import copy
import json

import pytest

from yaadein.builder import orchestrator as O
from yaadein.builder import script as S
from yaadein.builder.design import GiftDesign, SceneDesign
from yaadein.builder.state import BuildState, ComponentBrief, ComponentState, SceneState
from yaadein.core import llm as llm_client
from yaadein.core.db.repo import Q
from yaadein.core.schemas.scene import Script
from test_builder_design import CONCEPT, FakeModel, valid_design

TRAIN = Script.model_validate_json(S.EXAMPLE.read_text()).scenes[0]     # hand-written, fictional (M0)

# a design scene that the hand-written train scene realises
DESIGN_SCENE = SceneDesign.model_validate({
    "concept_scene": 0,
    "setting": {"id": "carriage", "what": "inside a night train carriage with rain", "time_of_day": "night"},
    "objects": [{"id": "snack", "what": "a small paper snack packet on the table", "does": ["opens when tapped"]},
                {"id": "table", "what": "the small table by the window", "does": []}],
    "effects": [{"id": "dust", "what": "soft dust motes drifting in the light", "does": []}],
    "camera": "glide from the aisle to the seat", "interaction": {"target": "snack", "gesture": "tap", "result": "opens"},
    "lines": [{"text": "one", "where": "carriage", "when": "after the camera"},
              {"text": "two", "where": "screen_bottom", "when": "after the tap"}],
    "beat": "warmth", "signature": True, "transition_out": "a wipe"})
NEEDS = {"carriage": ("kit:env/train_interior@2", {"time": "night", "rain_on_window": True, "window_view": "passing_lights"}),
         "snack": ("kit:prop/snack_packet@1", {"label": "murukku"}), "dust": ("kit:fx/dust_motes@1", {"density": "low"}),
         "camera": ("kit:cam/dolly@1", {})}
LINES = {"scene1.line1": "one", "scene1.line2": "two"}
THEME = S.theme_of(GiftDesign.model_validate(valid_design()))


def director_answer() -> dict:
    """The train scene as the Director would answer, with our text ids."""
    out = json.loads(json.dumps(S.from_scene(TRAIN)).replace("train.line1", "scene1.line1").replace("train.line2", "scene1.line2"))
    return out


def rules(out: dict, last=False) -> list[str]:
    scene = S.to_scene(S.SceneOut.model_validate(out), "scene1", "A title", True)
    return [i.rule for i in S.scene_issues(scene, DESIGN_SCENE, NEEDS, LINES, THEME, last)]


def test_parameters_are_converted_with_each_components_types():
    s = S.to_scene(S.SceneOut.model_validate(director_answer()), "scene1", "", True)
    assert s.environment.params == {"time": "night", "rain_on_window": True, "window_view": "passing_lights"}
    cam = next(c for c in s.timeline if c.do == "camera")
    assert cam.seconds == 6 and cam.from_ == "aisle"


def test_the_hand_written_scene_passes_every_check():
    assert rules(director_answer()) == []


def _without(out, pred):
    out = copy.deepcopy(out)
    out["timeline"] = [c for c in out["timeline"] if not pred(c)]
    return out


@pytest.mark.parametrize("break_it, rule", [
    (lambda o: o["environment"].update(use="kit:env/balcony@1", params=[]), "use_matched"),
    (lambda o: o.update(props=[]), "use_matched"),
    (lambda o: o.update(effects=[]), "use_matched"),
    (lambda o: [c.update(use="kit:cam/orbit@1") for c in o["timeline"] if c["do"] == "camera"], "use_matched"),
    (lambda o: o["props"][0].update(at="seat_left"), "anchor_kind"),
    (lambda o: o["props"][0].update(at="the_moon"), "unknown_anchor"),
    (lambda o: o["environment"]["params"].append({"name": "weather", "value": "snow"}), "bad_param"),
    (lambda o: o.pop("next"), "no_transition"),
])
def test_each_rule_is_caught(break_it, rule):
    out = director_answer()
    break_it(out)
    assert rule in rules(out)


def test_an_unwired_interaction_and_unshown_lines_are_caught():
    assert "interaction" in rules(_without(director_answer(), lambda c: c["at"] == "tap:snack"))
    assert "hint" in rules(_without(director_answer(), lambda c: c["do"] == "hint"))
    assert "line_not_shown" in rules(_without(director_answer(), lambda c: c.get("text") == "scene1.line2"))


def test_the_last_scene_needs_no_transition():
    out = director_answer()
    out.pop("next")
    assert "no_transition" not in rules(out, last=True)


def test_lines_become_editables_with_room_for_tweaks():
    m = S.lines_manifest({"scene1.line1": "“Is this your seat? Sorry.”"})
    e = m["scene1.line1"]
    assert e.value == "“Is this your seat? Sorry.”" and e.source == "concept" and e.max_chars == 60


# ---- the step -----------------------------------------------------------------------------------------------------

@pytest.fixture
async def matched(database):
    async with database.acquire() as conn:
        gift_id = await conn.fetchval(Q.create_gift, "hash", {})
        concept = await conn.fetchrow(Q.insert_concept, gift_id, 1, 0, 1, None, "journey", CONCEPT.model_dump(), {},
                                      None, "accepted")
        row = await O.start(conn, gift_id, concept["id"])
    await database.execute("UPDATE builds SET locked_by = 'me' WHERE id = $1", row["id"])
    ctx = O.StepContext(row["id"], BuildState.model_validate(row["state"]), owner="me")
    d = GiftDesign.model_validate(valid_design())
    ctx.state.design = d.model_dump(exclude={"scenes"})
    ctx.state.scenes = []
    for i, s in enumerate(d.scenes):
        ctx.state.scenes.append(SceneState(index=i, design=s.model_dump(), matches=[
            {"element": f"place_{i}", "verdict": "fits", "component": "kit:env/train_interior@2", "params": {"time": "night"}},
            {"element": f"object_{i}", "verdict": "no", "build": "paper_packet"},
            {"element": f"table_{i}", "verdict": "part_of_setting"},
            {"element": f"glow_{i}", "verdict": "fits", "component": "kit:fx/glow_grow@1", "params": {}},
            {"element": "camera", "verdict": "fits", "component": "kit:cam/dolly@1", "params": {}}]))
    ctx.state.components = {"paper_packet": ComponentState(
        brief=ComponentBrief(id="paper_packet", kind="prop", what="a paper snack packet that opens"),
        status="done", ref="kit:prop/snack_packet@1")}
    return ctx


def test_required_components_come_from_matches_and_built_briefs(matched):
    needs = S.required(matched.state.scenes[0], matched.state.components)
    assert needs == {"place_0": ("kit:env/train_interior@2", {"time": "night"}),
                     "object_0": ("kit:prop/snack_packet@1", None),
                     "glow_0": ("kit:fx/glow_grow@1", {}), "camera": ("kit:cam/dolly@1", {})}
    matched.state.components["paper_packet"].status = "by_hand"
    with pytest.raises(O.BuildFailed, match="no built component"):
        S.required(matched.state.scenes[0], matched.state.components)


def scene_answer(i: int, last: bool) -> dict:
    d = GiftDesign.model_validate(valid_design()).scenes[i]
    lines = S.line_ids(i, d)
    cues = [{"at": "start", "do": "camera", "use": "kit:cam/dolly@1", "from_anchor": "aisle", "to": "seat_left", "seconds": 4},
            {"at": "camera_done", "do": "hint", "target": f"object_{i}", "label": "tap"},
            {"at": f"tap:object_{i}", "do": "play", "target": f"object_{i}", "animation": "open"},
            {"at": f"tap:object_{i}", "do": "effect", "use": "kit:fx/glow_grow@1", "target": f"object_{i}"},
            *[{"at": f"tap:object_{i}", "do": "show", "text": t, "style": "kit:text/caption@1", "on": "screen.bottom"} for t in lines],
            {"at": f"tap:object_{i}", "do": "allow_continue"}]
    return {"environment": {"use": "kit:env/train_interior@2", "params": [{"name": "time", "value": "night"}]},
            "props": [{"id": f"object_{i}", "use": "kit:prop/snack_packet@1", "at": "seat_left.table", "params": []}],
            "timeline": cues, **({} if last else {"next": {"use": "kit:transition/fade@1", "params": []}})}


async def test_the_step_scripts_every_scene_and_starts_the_manifest(matched, monkeypatch, database):
    n = len(matched.state.scenes)
    broken = scene_answer(0, False)
    broken["props"][0]["at"] = "the_moon"
    fake = FakeModel([broken] + [scene_answer(i, i == n - 1) for i in range(n)])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await S.step(matched)
    assert "isn't an anchor" in fake.calls[1]["messages"][-1]["content"]          # repaired with the exact issue
    assert [s.script["id"] for s in matched.state.scenes] == [f"scene{i + 1}" for i in range(n)]
    assert matched.state.scenes[0].script["title"] == CONCEPT.scenes[0].title
    eds = matched.state.texts.manifest["editables"]
    assert eds["scene1.line1"]["value"] == CONCEPT.scenes[0].text_on_screen[0]
    assert len(eds) == sum(len(s.text_on_screen) for s in CONCEPT.scenes)
    saved = BuildState.model_validate((await database.fetchrow(Q.get_build, matched.build_id))["state"])
    assert saved.scenes[-1].script is not None or saved.scenes[0].script is not None   # saved scene by scene


async def test_a_resumed_step_keeps_scenes_already_scripted(matched, monkeypatch):
    n = len(matched.state.scenes)
    matched.state.scenes[0].script = {"id": "scene1", "kept": True}
    fake = FakeModel([scene_answer(i, i == n - 1) for i in range(1, n)])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await S.step(matched)
    assert matched.state.scenes[0].script == {"id": "scene1", "kept": True} and len(fake.calls) == n - 1


def test_a_camera_move_without_a_duration_gets_the_default():
    out = director_answer()
    for c in out["timeline"]:
        if c["do"] == "camera":
            c.pop("seconds")
    s = S.to_scene(S.SceneOut.model_validate(out), "scene1", "", True)
    assert next(c for c in s.timeline if c.do == "camera").seconds == S.CAMERA_SECONDS
    assert "missing_field" not in rules(out)


# ---- photos (M5) ---------------------------------------------------------------------------------------------------

@pytest.fixture
async def with_photo(matched, database, monkeypatch, tmp_path):
    """Scene 1's object shows the sender's photo P1 (a fictional landscape drawn in code), matched to the polaroid."""
    from yaadein.builder.verifier.component_test import sample_photo
    from yaadein.core import storage
    from yaadein.core.config import settings
    monkeypatch.setattr(settings(), "storage_dir", tmp_path / "storage")
    storage.put("uploads/x/p.jpg", sample_photo((1600, 1200)))
    row = await database.fetchrow(Q.insert_upload, matched.state.gift_id, "photo", "uploads/x/p.jpg", None,
                                  "image/jpeg", 1600, 1200, None)
    await database.execute("UPDATE uploads SET caption = 'The pier at sunset' WHERE id = $1", row["id"])
    s0 = matched.state.scenes[0]
    s0.design["objects"][0]["photo"] = "P1"
    s0.matches[1] = {"element": "object_0", "verdict": "fits", "component": "kit:prop/polaroid@1",
                     "params": {"photo": "p1", "tilt": "left"}}
    return matched


async def test_photos_are_pinned_by_code_and_join_the_manifest_with_their_captions(with_photo, monkeypatch, tmp_path):
    n = len(with_photo.state.scenes)
    answers = [scene_answer(i, i == n - 1) for i in range(n)]
    answers[0]["props"][0].update(use="kit:prop/polaroid@1", params=[{"name": "photo", "value": "p2"}])
    for c in answers[0]["timeline"]:
        if c["do"] == "play":
            c["animation"] = "lift"
    monkeypatch.setattr(llm_client, "complete_json", FakeModel(answers))
    await S.step(with_photo)
    prop = with_photo.state.scenes[0].script["props"][0]
    assert prop["params"]["photo"] == "p1"                       # the model wrote p2; code put the matched photo back
    m = with_photo.state.texts.manifest
    assert m["photos"] == {"p1": {"file": "media/p1.jpg", "width": 1280, "height": 960, "caption": "photos.p1"}}
    assert m["editables"]["photos.p1"]["value"] == "The pier at sunset"
    assert m["editables"]["photos.p1"]["source"] == "caption"
    upload = with_photo.state.texts.photo_uploads["p1"]

    from yaadein.builder import photos as PH
    await PH.write_media(with_photo.state.gift_id, {"p1": upload}, tmp_path / "gift")
    from PIL import Image
    img = Image.open(tmp_path / "gift" / "media" / "p1.jpg")
    assert img.size == (1280, 960) and not img.getexif()         # a web copy, no metadata


def test_a_scene_may_only_show_the_photos_its_design_gives_it():
    design = DESIGN_SCENE.model_copy(deep=True)
    design.objects[0].photo = "P1"
    needs = {**NEEDS, "snack": ("kit:prop/polaroid@1", {"photo": "p1"})}
    out = director_answer()
    snack = next(p for p in out["props"] if p["id"] == "snack")
    snack.update(use="kit:prop/polaroid@1", params=[{"name": "photo", "value": "p1"}])
    for c in out["timeline"]:
        if c["do"] == "play" and c.get("target") == "snack":
            c["animation"] = "lift"
    scene = S.pin_photos(S.to_scene(S.SceneOut.model_validate(out), "scene1", "", True), needs)
    assert [i.rule for i in S.scene_issues(scene, design, needs, LINES, THEME, False)] == []
    # an extra print the design never asked for, with a photo of its own: caught
    out["props"].append({"id": "extra", "use": "kit:prop/polaroid@1", "at": "seat_left.table",
                         "params": [{"name": "photo", "value": "p4"}]})
    scene = S.pin_photos(S.to_scene(S.SceneOut.model_validate(out), "scene1", "", True), needs)
    assert "unknown_photo" in [i.rule for i in S.scene_issues(scene, design, needs, LINES, THEME, False)]
