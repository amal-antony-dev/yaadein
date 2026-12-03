"""The Author (M3b), without real models or a browser: the code checks catch what a component may not do, the
metadata is built by code, a failing attempt's problems go back to the next one, a passing one becomes the build's
own gift: component, every attempt is recorded, environments and hopeless components fall back to by-hand."""

from pathlib import Path

import pytest

from yaadein.builder import author as A
from yaadein.builder import orchestrator as O
from yaadein.builder import player_build
from yaadein.builder.state import BuildState, ComponentBrief, ComponentState, Issue
from yaadein.builder.verifier import component_test as CT
from yaadein.core import kit
from yaadein.core import llm as llm_client
from yaadein.core.config import settings
from yaadein.core.db.repo import Q
from test_builder_design import CONCEPT, FakeModel

CODE = '''import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import * as THREE from "three";
import { StyledMaterial, type PropProps } from "@yaadein/runtime";

export default function Lantern({ params, animation, highlighted }: PropProps<{ glow?: "soft" | "bright" }>) {
  const flame = useRef<THREE.Mesh>(null);
  useFrame(() => { if (flame.current) flame.current.scale.setScalar(animation?.name === "light_up" ? 1.6 : 1); });
  return (
    <group>
      <mesh position={[0, 0.1, 0]}><cylinderGeometry args={[0.06, 0.07, 0.2, 8]} /><StyledMaterial role="metal" /></mesh>
      <mesh ref={flame} position={[0, 0.12, 0]}><sphereGeometry args={[0.03, 8, 6]} />
        <StyledMaterial role="light" emissive={params.glow === "bright" || highlighted ? 1 : 0.5} /></mesh>
    </group>
  );
}
'''
BRIEF = ComponentBrief(id="paper_lantern", kind="prop", what="A small paper lantern with a candle that lights up when tapped",
                       params={"glow": "how bright the candle burns"}, animations=["light_up"], style="low_poly")


def reply(**override) -> dict:
    out = {"description": "A small paper lantern that lights up.", "footprint": [0.15, 0.15], "animations": ["light_up"],
           "params": [{"name": "glow", "type": "choice", "choices": ["soft", "bright"], "default": "soft",
                       "what": "candle brightness"}], "code": CODE}
    out.update(override)
    return out


def rules(**override) -> list[str]:
    return [i.rule for i in A.code_issues(A.AuthorOut.model_validate(reply(**override)), BRIEF, "prop")]


def test_a_good_component_passes_the_code_checks():
    assert rules() == []


@pytest.mark.parametrize("override, rule", [
    ({"code": 'import x from "lodash";\n' + CODE}, "import"),
    ({"code": 'import { Text } from "@react-three/drei";\n' + CODE}, "loads_files"),
    ({"code": CODE.replace("useFrame(() => {", "useFrame(() => { fetch('/x');")}, "forbidden_api"),
    ({"code": CODE.replace("useFrame(() => {", "useFrame(() => { import('./x');")}, "forbidden_api"),
    ({"code": CODE + '\nconst u = "https://cdn.example/model.glb";'}, "loads_files"),
    ({"code": CODE.replace("export default function", "export function")}, "no_default_export"),
    ({"code": CODE + "//" + "x" * A.MAX_CODE}, "too_long"),
    ({"params": []}, "brief_param"),
    ({"params": [{"name": "glow", "type": "choice", "choices": ["soft"], "default": "dim"}]}, "param_choice"),
    ({"params": [{"name": "glow", "type": "text", "default": "x"}, {"name": "size", "type": "number", "default": "1"}]},
     "param_unused"),
    ({"footprint": []}, "footprint"),
    ({"footprint": [5, 5]}, "footprint"),
    ({"animations": []}, "brief_animation"),
    ({"code": CODE.replace('PropProps<{ glow?: "soft" | "bright" }>', 'PropProps<{ glow?: "soft" | "bright"; tone?: "a" | "b" }>'),
      "params": [{"name": "glow", "type": "choice", "choices": ["soft", "bright"], "default": "soft"},
                 {"name": "tone", "type": "choice", "choices": ["a", "b"], "default": "a"}]}, "param_unused"),
    ({"animations": ["light_up", "spin"]}, "animation_unused"),
])
def test_each_rule_is_caught(override, rule):
    assert rule in rules(**override)


def test_metadata_is_built_by_code():
    out = A.AuthorOut.model_validate(reply(params=[
        {"name": "glow", "type": "choice", "choices": ["soft", "bright"], "default": "soft"},
        {"name": "size", "type": "number", "minimum": 0.5, "maximum": 2, "default": "1.2"},
        {"name": "lit", "type": "boolean", "default": "true"}]))
    c = A.component("paper_lantern", "prop", "draft2", out)
    assert c.ref == "gift:prop/paper_lantern@draft2" and c.status == "draft" and c.footprint == (0.15, 0.15)
    assert c.params["properties"]["size"] == {"type": "number", "minimum": 0.5, "maximum": 2, "default": 1.2}
    assert A.defaults(out) == {"glow": "soft", "size": 1.2, "lit": True}


def test_the_test_gift_puts_a_prop_on_the_plinth_plays_it_then_taps_it():
    script, _ = CT.test_gift("gift:prop/x@draft1", "prop", "x", {}, ["open"], [0.2, 0.2], "toon")
    s = script["scenes"][0]
    assert s["environment"]["params"]["frame"] == "small" and s["props"][0]["at"] == "plinth.top"
    assert {"at": f"start+{CT.PLAY_AT}s", "do": "play", "target": "x", "animation": "open"} in s["timeline"]
    hint = next(c for c in s["timeline"] if c["do"] == "hint")
    assert hint["at"] == f"start+{CT.HINT_AT}s" and CT.HINT_AT > CT.PLAY_AT + 2   # the highlight comes after the shots
    assert CT.frame_for([1.5, 0.4]) == "large"


def test_the_prompt_shows_the_contract_the_example_and_the_brief():
    system, user = A.prompt(BRIEF, "prop", "low_poly")
    assert "export interface PropProps" in system and "kit:prop/desk_lamp" in system
    assert "paper_lantern" in user and "light_up" in user


# ---- build_one, with a fake model and a faked render ----------------------------------------------------------------

@pytest.fixture
async def ctx(database, tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "storage_dir", tmp_path / "storage")
    monkeypatch.setattr(settings(), "author_models", ["fake-author"])
    monkeypatch.setattr(settings(), "judge_models", ["fake-judge"])
    monkeypatch.setattr(A, "_broken", set())
    async with database.acquire() as conn:
        gift_id = await conn.fetchval(Q.create_gift, "hash", {})
        concept = await conn.fetchrow(Q.insert_concept, gift_id, 1, 0, 1, None, "journey", CONCEPT.model_dump(), {},
                                      None, "accepted")
        row = await O.start(conn, gift_id, concept["id"])
    await database.execute("UPDATE builds SET locked_by = 'me' WHERE id = $1", row["id"])
    c = O.StepContext(row["id"], BuildState.model_validate(row["state"]), owner="me")
    c.state.components = {"paper_lantern": ComponentState(brief=BRIEF)}
    return c


def fake_render(monkeypatch, findings_per_call: list[list[Issue]]):
    builds = []

    def build(out: Path, gift_kit=None, typecheck=False):
        builds.append(sorted(p.relative_to(gift_kit).as_posix() for p in gift_kit.rglob("*") if p.is_file()))
        out.mkdir(parents=True, exist_ok=True)
        return out

    async def render(gift, dist, out, kind, name, animated, surfaces=None):
        out.mkdir(parents=True, exist_ok=True)
        for f in ("before.png", "after.png"):
            (out / f).write_bytes(b"png")
        return CT.ComponentReport(findings=findings_per_call.pop(0), before=out / "before.png", after=out / "after.png")
    monkeypatch.setattr(player_build, "build", build)
    monkeypatch.setattr(CT, "render", render)
    return builds


GOOD_JUDGE = {"looks_like_brief": True, "score": 4, "problems": []}


async def test_a_component_that_fails_then_passes_becomes_the_builds_own(ctx, monkeypatch, database):
    builds = fake_render(monkeypatch, [[Issue(path="paper_lantern", rule="runtime_error", message="error in the browser: boom")], []])
    fake = FakeModel([reply(), reply(), GOOD_JUDGE])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await A.build_one(ctx, "paper_lantern")
    c = ctx.state.components["paper_lantern"]
    assert c.status == "done" and c.ref == "gift:prop/paper_lantern@draft2" and c.attempts == 2
    assert "boom" in fake.calls[1]["messages"][-1]["content"]                 # the problem went back
    assert builds[0] == ["prop/paper_lantern/draft1/component.json", "prop/paper_lantern/draft1/index.tsx"]
    own = player_build.components_dir(ctx.build_id) / "prop" / "paper_lantern"
    assert [p.name for p in own.iterdir()] == ["draft2"]
    assert kit.load_dir(player_build.components_dir(ctx.build_id))["gift:prop/paper_lantern@draft2"].footprint == (0.15, 0.15)
    rows = await database.fetch("SELECT * FROM author_attempts WHERE build_id = $1 ORDER BY attempt", ctx.build_id)
    assert [r["passed"] for r in rows] == [False, True] and rows[0]["reason"].startswith("runtime_error")
    assert rows[1]["judge"]["score"] == 4 and rows[1]["code"] == CODE and len(rows[1]["screenshots"]) == 2
    assert fake.calls[-1]["messages"][0]["images"] == [b"png", b"png"]       # the judge saw the screenshots


async def test_the_judge_can_fail_an_attempt(ctx, monkeypatch):
    fake_render(monkeypatch, [[] for _ in range(A.MAX_ATTEMPTS)])
    bad = {"looks_like_brief": False, "score": 2, "problems": ["it looks like a can, not a lantern"]}
    monkeypatch.setattr(llm_client, "complete_json", FakeModel([reply(), bad] * A.MAX_ATTEMPTS))
    await A.build_one(ctx, "paper_lantern")
    c = ctx.state.components["paper_lantern"]
    assert c.status == "by_hand" and c.attempts == A.MAX_ATTEMPTS and "looks like a can" in c.findings[0].message


async def test_without_a_vision_model_code_checks_decide(ctx, monkeypatch, database):
    fake_render(monkeypatch, [[]])

    async def model(model, system, messages, schema, **kw):
        if model == "fake-judge":
            raise llm_client.LLMBusy("overloaded")
        return llm_client.LLMResult(raw=__import__("json").dumps(reply()), seconds=0.1, tokens=100)
    monkeypatch.setattr(llm_client, "complete_json", model)
    await A.build_one(ctx, "paper_lantern")
    assert ctx.state.components["paper_lantern"].status == "done"
    assert (await database.fetchrow("SELECT judge FROM author_attempts WHERE build_id = $1", ctx.build_id))["judge"] is None


async def test_bad_code_never_reaches_the_browser(ctx, monkeypatch):
    builds = fake_render(monkeypatch, [[]])
    monkeypatch.setattr(llm_client, "complete_json", FakeModel([reply(code='import x from "lodash";\n' + CODE),
                                                                reply(), GOOD_JUDGE]))
    await A.build_one(ctx, "paper_lantern")
    assert len(builds) == 1 and ctx.state.components["paper_lantern"].ref.endswith("@draft2")


async def test_an_environment_no_author_could_build_waits_for_us(ctx, monkeypatch):
    ctx.state.components = {"night_train": ComponentState(brief=ComponentBrief(
        id="night_train", kind="env", what="inside a night train carriage", anchors={"seat_left": "where a prop sits"}))}
    fake_render(monkeypatch, [])
    bad = reply(code=ENV_CODE, anchors=[])                       # declares no anchors: fails the code checks
    monkeypatch.setattr(llm_client, "complete_json", FakeModel([bad] * A.MAX_ATTEMPTS))
    with pytest.raises(O.Pause, match="night_train"):
        await A.build_components(ctx)
    assert ctx.state.components["night_train"].status == "by_hand"


ENV_CODE = '''import { Anchor, StyledMaterial, type EnvProps } from "@yaadein/runtime";
export default function Carriage(_: EnvProps) {
  return (
    <group>
      <mesh rotation-x={-Math.PI / 2}><planeGeometry args={[3, 8]} /><StyledMaterial role="floor" /></mesh>
      <Anchor name="start" position={[0, 1.6, 3]} />
      <Anchor name="seat_left" position={[-0.8, 0.7, 0]} />
      <Anchor name="seat_left.view" position={[0.3, 1.3, 1.2]} />
    </group>
  );
}
'''
ENV_ANCHORS = [{"name": "start", "kind": "viewpoint"}, {"name": "seat_left", "kind": "surface", "size": [0.5, 0.4]},
               {"name": "seat_left.view", "kind": "viewpoint"}]
ENV_BRIEF = ComponentBrief(id="night_train", kind="env", what="inside a night train carriage with facing seats",
                           anchors={"seat_left": "a table top by the left seat"})


def env_rules(**override) -> list[str]:
    out = {"description": "A train carriage at night.", "params": [], "anchors": ENV_ANCHORS,
           "shows": ["facing seats", "a small table", "windows"], "code": ENV_CODE, **override}
    return [i.rule for i in A.code_issues(A.AuthorOut.model_validate(out), ENV_BRIEF, "env")]


def test_a_good_environment_passes_the_code_checks():
    assert env_rules() == []


@pytest.mark.parametrize("override, rule", [
    ({"anchors": ENV_ANCHORS + [{"name": "window", "kind": "point"}]}, "anchor_unregistered"),
    ({"anchors": [a for a in ENV_ANCHORS if a["kind"] != "surface"]}, "anchor_missing"),
    ({"anchors": [{**ENV_ANCHORS[0]}, {**ENV_ANCHORS[1], "size": []}, ENV_ANCHORS[2]]}, "surface_size"),
    ({"anchors": ENV_ANCHORS[:1] + [{"name": "bench.view", "kind": "viewpoint"}]}, "view_without_spot"),
    ({"anchors": [ENV_ANCHORS[0], ENV_ANCHORS[2], {"name": "table", "kind": "surface", "size": [1, 1]}]}, "brief_anchor"),
    ({"shows": ["seats"]}, "shows"),
    ({"anchors": ENV_ANCHORS + [{"name": "Bad Name", "kind": "point"}]}, "anchor_name"),
])
def test_each_environment_rule_is_caught(override, rule):
    assert rule in env_rules(**override)


def test_an_environments_metadata_carries_its_anchors_and_what_it_shows():
    out = A.AuthorOut.model_validate({"description": "x", "anchors": ENV_ANCHORS, "shows": ["a", "b", "c"], "code": ENV_CODE})
    c = A.component("night_train", "env", "draft1", out)
    assert c.anchors["seat_left"].size == (0.5, 0.4) and c.anchors["start"].kind == "viewpoint"
    assert c.shows == ["a", "b", "c"] and c.footprint is None


async def test_what_cant_be_built_is_left_out_unless_it_is_essential(ctx, monkeypatch):
    from test_builder_design import valid_design
    from yaadein.builder.design import GiftDesign
    from yaadein.builder.state import SceneState
    d = GiftDesign.model_validate(valid_design()).scenes[0].model_dump()
    d["effects"] = [{"id": "light_beams", "what": "soft beams of light from above", "does": []}]
    d["lines"][0]["where"] = "light_beams"
    ctx.state.scenes = [SceneState(index=0, design=d, matches=[
        {"element": "light_beams", "verdict": "no", "build": "light_beams"},
        {"element": d["interaction"]["target"], "verdict": "no", "build": "paper_lantern"}])]
    ctx.state.components = {
        "light_beams": ComponentState(brief=ComponentBrief(id="light_beams", kind="fx", what="soft beams of light"), status="by_hand"),
        "paper_lantern": ComponentState(brief=BRIEF, status="by_hand")}
    assert A.simplify(ctx) == ["light_beams"]
    s = ctx.state.scenes[0]
    assert s.design["effects"] == [] and s.design["lines"][0]["where"] == "screen_bottom"
    assert s.matches[0]["verdict"] == "dropped" and ctx.state.components["light_beams"].status == "failed"
    assert ctx.state.components["paper_lantern"].status == "by_hand"          # the touched object still waits
    with pytest.raises(O.Pause, match="paper_lantern"):
        await A.build_components(ctx)


async def test_a_pass_with_notes_is_improved_until_good_enough(ctx, monkeypatch):
    fake_render(monkeypatch, [[] for _ in range(A.MAX_ATTEMPTS)])
    rough = {"looks_like_brief": True, "score": 3, "problems": ["the candle doesn't glow"]}
    better = {"looks_like_brief": True, "score": 4, "problems": ["the handle is thin"]}
    worse = {"looks_like_brief": True, "score": 3, "problems": ["now it is too tall"]}
    fake = FakeModel([reply(), rough, reply(), better] + [reply(), worse] * (A.MAX_ATTEMPTS - 2))
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await A.build_one(ctx, "paper_lantern")
    c = ctx.state.components["paper_lantern"]
    assert c.status == "done" and c.ref.endswith("@draft2") and c.attempts == 2   # a 4/5 pass is good enough
    assert "the candle doesn't glow" in fake.calls[2]["messages"][-1]["content"]   # the notes went back to improve
    own = player_build.components_dir(ctx.build_id) / "prop" / "paper_lantern"
    assert [p.name for p in own.iterdir()] == ["draft2"]                          # only the winner is kept
    assert c.findings[0].rule == "judge_note"


async def test_the_best_pass_wins_when_none_is_good_enough(ctx, monkeypatch):
    fake_render(monkeypatch, [[] for _ in range(A.MAX_ATTEMPTS)])
    def v(score):
        return {"looks_like_brief": True, "score": score, "problems": [f"note {score}"]}
    monkeypatch.setattr(llm_client, "complete_json", FakeModel([reply(), v(3), reply(), {**v(3), "problems": ["x"]}]
                                                              + [reply(), v(3)] * (A.MAX_ATTEMPTS - 2)))
    await A.build_one(ctx, "paper_lantern")
    c = ctx.state.components["paper_lantern"]
    assert c.status == "done" and c.ref.endswith("@draft1") and c.attempts == A.MAX_ATTEMPTS   # ties: the earliest


def test_an_effect_is_tested_against_a_baseline_in_a_bright_and_a_dark_room():
    script, _ = CT.test_gift("gift:fx/x@draft1", "fx", "x", {}, [], None, "low_poly")
    ids = [s["id"] for s in script["scenes"]]
    assert ids == ["base_bright", "fx_bright", "base_dark", "fx_dark"]
    base, fx = script["scenes"][2], script["scenes"][3]
    assert "effects" not in base and fx["effects"] == [{"use": "gift:fx/x@draft1", "params": {}}]
    assert base["environment"] == fx["environment"] and fx["environment"]["params"]["light"] == "dark"
    assert sum(s["signature"] for s in script["scenes"]) == 1


def test_an_effect_author_sees_both_kinds_of_effect():
    fx = ComponentBrief(id="falling_rain", kind="fx", what="gentle rain falling across the scene")
    system, _ = A.prompt(fx, "fx", "low_poly")
    assert "kit:fx/glow_grow" in system and "kit:fx/fireflies" in system and "SCENE-WIDE" in system


def test_an_environment_author_sees_the_anchor_rules_and_a_kit_place():
    system, user = A.prompt(ENV_BRIEF, "env", "low_poly")
    assert "kit:env/quiet_corridor" in system and "<Anchor name=" in system and "seat_left" in user


async def test_an_author_may_ask_the_director_once(ctx, monkeypatch, database):
    await database.execute("UPDATE gifts SET sender_name = 'Rohan', recipient_name = 'Kavya', nickname = 'Kavu' "
                           "WHERE id = $1", ctx.state.gift_id)
    fake_render(monkeypatch, [[]])
    ask = {"description": "x", "question": "Is the lantern round or square?"}
    leaky = {"answer": "Round, like the one Kavu hung up."}                 # names a person: repaired
    clean = {"answer": "Round, a paper lantern with a small handle."}
    fake = FakeModel([ask, leaky, clean, reply(), GOOD_JUDGE])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await A.build_one(ctx, "paper_lantern")
    assert "don't name the people" in fake.calls[2]["messages"][-1]["content"]
    assert "Round, a paper lantern with a small handle." in fake.calls[3]["messages"][-1]["content"]
    assert "Kavu" not in " ".join(m["content"] for m in fake.calls[3]["messages"])    # the Author never saw it
    assert ctx.state.components["paper_lantern"].status == "done"
    (msg,) = ctx.state.messages
    assert msg.kind == "clarify" and msg.sender == "author:paper_lantern" and msg.answer.startswith("Round")


async def test_a_second_question_gets_no_answer(ctx, monkeypatch):
    fake_render(monkeypatch, [[]])
    q = {"description": "x", "question": "Round or square?"}
    fake = FakeModel([q, {"answer": "Round."}, q, reply(), GOOD_JUDGE])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await A.build_one(ctx, "paper_lantern")
    assert "build the component from the brief as it is" in fake.calls[3]["messages"][-1]["content"]
    assert len(ctx.state.messages) == 1 and ctx.state.components["paper_lantern"].status == "done"
