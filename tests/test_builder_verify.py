"""The Verify step (M3a slice 5), without a browser: what the play-through's measurements mean (framing, texts),
and the step's loop: flagged scenes go back to the Director with the findings, a clean replay passes, blocking
findings fail the build, warnings stay in the report, screenshots are stored. The real browser run is in
tests/e2e/test_verify_playthrough.py. FICTIONAL data only."""

from pathlib import Path

import pytest

from yaadein.builder import letter as L
from yaadein.builder import orchestrator as O
from yaadein.builder import verify as V
from yaadein.builder.state import Issue
from yaadein.builder.steps import STEP_HANDLERS
from yaadein.builder.verifier import playthrough as PT
from yaadein.core import llm as llm_client
from yaadein.core import storage
from yaadein.core.db.repo import Q
from test_builder_design import FakeModel
from test_builder_letter import GOOD, scripted  # noqa: F401 (fixture)
from test_builder_script import scene_answer

VIEW = {"x": 100, "y": 100, "points": 9, "onScreen": 9, "seen": 9, "height": 0.12}


def rules(view) -> list[str]:
    return [i.rule for i in PT.framing_issues("scene1", "snack", view, "phone")]


def test_a_well_framed_prop_passes():
    assert rules(VIEW) == []


@pytest.mark.parametrize("override, rule", [
    ({"onScreen": 3, "seen": 3}, "out_of_frame"),
    ({"seen": 2}, "hidden"),
    ({"height": 0.02}, "too_small"),
])
def test_bad_framing_is_named(override, rule):
    assert rule in rules({**VIEW, **override})


def test_a_prop_that_isnt_drawn_blocks():
    assert rules(None) == ["prop_missing"] and "prop_missing" in PT.BLOCKING


BOX = {"left": 20, "right": 340, "top": 100, "bottom": 160, "width": 360, "height": 740, "lines": 2, "text": "one"}


@pytest.mark.parametrize("override, rule", [
    ({"left": -40}, "text_off_screen"),
    ({"bottom": 800}, "text_off_screen"),
    ({"lines": 3}, "text_too_many_lines"),
    ({"text": "something else"}, "text_wrong"),
])
def test_text_problems_are_named(override, rule):
    want = {"value": "one", "max_lines": 2}
    assert [i.rule for i in PT.text_issues("scene1", "scene1.line1", {**BOX, **override}, want, "phone")] == [rule]
    assert PT.text_issues("scene1", "scene1.line1", BOX, want, "phone") == []
    assert [i.rule for i in PT.text_issues("scene1", "x", None, want, "phone")] == ["text_missing"]


def test_the_step_is_registered():
    assert STEP_HANDLERS["verify"] is V.step


# ---- the step -----------------------------------------------------------------------------------------------------

def report(*findings: Issue, shots=()) -> PT.PlayReport:
    return PT.PlayReport(findings=list(findings), screenshots=list(shots))


@pytest.fixture
def written(scripted, tmp_path, monkeypatch):  # noqa: F811
    scripted.state.texts.manifest["editables"].update(L.editables(L.Letter.model_validate(GOOD)))
    monkeypatch.setattr(storage, "put", lambda key, data: stored.__setitem__(key, data))
    stored: dict[str, bytes] = {}
    shot = tmp_path / "phone-scene1.png"
    shot.write_bytes(b"png")
    scripted.stored, scripted.shot = stored, shot
    return scripted


def fake_plays(monkeypatch, reports: list[PT.PlayReport]) -> list[dict]:
    played = []

    async def play_build(ctx, target, eds, out: Path):
        played.append({"scenes": [s.script for s in ctx.state.scenes], "target": target})
        return reports.pop(0)
    monkeypatch.setattr(V, "play_build", play_build)
    return played


OFF = Issue(path="scene1", rule="out_of_frame", message="when the camera settles, 'object_0' is mostly off screen")


async def test_a_flagged_scene_is_rewritten_with_the_findings_then_passes(written, monkeypatch):
    n = len(written.state.scenes)
    played = fake_plays(monkeypatch, [report(OFF), report(shots=[written.shot])])
    fake = FakeModel([scene_answer(0, n == 1), {"matches": False, "score": 2, "missing": ["the train window"]}])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await V.step(written)
    prompt = fake.calls[0]["messages"][0]["content"]
    assert "YOUR PREVIOUS VERSION" in prompt and "mostly off screen" in prompt
    assert len(played) == 2 and played[0]["target"] == "both"
    assert written.state.scenes[0].issues[0].rule == "out_of_frame"
    r = written.state.report
    assert r.ok and r.screenshots == [f"builds/{written.build_id}/screens/phone-scene1.png"]
    assert [(f.path, f.rule) for f in r.findings] == [("storyboard:scene1", "storyboard")]   # advisory only
    assert "the train window" in r.findings[0].message
    assert written.stored[r.screenshots[0]] == b"png"


async def test_warnings_that_stay_are_reported_not_fatal(written, monkeypatch):
    n = len(written.state.scenes)
    fake_plays(monkeypatch, [report(OFF)] * (V.MAX_ROUNDS + 1))
    monkeypatch.setattr(llm_client, "complete_json", FakeModel([scene_answer(0, n == 1)] * V.MAX_ROUNDS))
    await V.step(written)
    assert written.state.report.ok and [f.rule for f in written.state.report.findings] == ["out_of_frame"]


async def test_blocking_findings_fail_the_build_with_the_report_kept(written, monkeypatch):
    dead = Issue(path="gift", rule="console_error", message="error in the browser (phone): boom")
    fake_plays(monkeypatch, [report(dead)])
    with pytest.raises(O.BuildFailed, match="boom"):
        await V.step(written)
    assert written.state.report.ok is False


async def test_a_rewrite_that_breaks_the_rules_keeps_the_old_scene(written, monkeypatch):
    old = dict(written.state.scenes[0].script)
    broken = scene_answer(0, False)
    broken["props"][0]["at"] = "the_moon"
    fake_plays(monkeypatch, [report(OFF), report(OFF)])
    monkeypatch.setattr(llm_client, "complete_json", FakeModel([broken] * 6))
    await V.step(written)
    assert written.state.scenes[0].script == old
    assert written.state.report.findings == [OFF]


async def test_texts_must_be_written_first(scripted):  # noqa: F811
    with pytest.raises(O.BuildFailed, match="texts"):
        await V.step(scripted)


def test_a_cramped_view_is_a_framing_finding():
    assert "cramped" in rules({**VIEW, "clutter": 0.4})
    assert "cramped" not in rules({**VIEW, "clutter": 0.09})


async def test_variety_warns_when_a_gift_reuses_nearly_the_same_kit(written, database):  # noqa: F811
    from yaadein.builder import inspector
    other = await database.fetchval(                              # an earlier, finished gift's build
        "INSERT INTO builds (gift_id, concept_id, status, step, state) VALUES ($1, $2, 'ready', 'preview', '{}') "
        "RETURNING id", written.state.gift_id, written.state.concept_id)
    refs = {"kit:env/train_interior@2", "kit:prop/snack_packet@1", "kit:text/letter@1"}
    await database.execute(Q.record_kit_uses, other, sorted(refs))
    assert [f.rule for f in await inspector.variety(written.build_id, refs)] == ["similar_gift"]
    assert await inspector.variety(written.build_id, {"kit:env/balcony@1"}) == []
