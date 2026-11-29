"""The Texts step (M3a slice 4), with a fake model: the letter's form is checked by code, the checker's findings
must quote the draft, findings go back to the Director as a revision, a letter that stays unfaithful fails the
build, a written letter survives a resume, and the whole gift is assembled and validated. FICTIONAL data only."""

import pytest

from yaadein.builder import letter as L
from yaadein.builder import orchestrator as O
from yaadein.builder import script as S
from yaadein.builder.design import GiftDesign
from yaadein.builder.state import BuildState, SceneState, TextsState
from yaadein.builder.steps import STEP_HANDLERS
from yaadein.core import llm as llm_client
from yaadein.core.db.repo import Q
from test_builder_design import CONCEPT, FakeModel, valid_design
from test_builder_script import scene_answer

BASICS = {"sender_name": "Rohan", "recipient_name": "Kavya", "nickname": "Kavu"}
GOOD = {"letter": "Kavu,\n\nFrom a borrowed seat on the Chennai Mail to every Sunday coffee on our balcony, you have "
                  "been my calm and my courage.\n\nWhen everything was hard, you held it together, and you still "
                  "made us laugh. I don't say it enough: thank you.\n\nHere's to many more Sundays.",
        "signoff": "Always yours, Rohan"}


def rules(**override) -> list[str]:
    return [i.rule for i in L.letter_issues(L.Letter.model_validate({**GOOD, **override}), BASICS)]


def test_a_good_letter_passes():
    assert rules() == []


@pytest.mark.parametrize("override, rule", [
    ({"letter": GOOD["letter"] + " More." * 200}, "too_long"),
    ({"letter": "Kavu,\n\nThank you."}, "too_short"),
    ({"letter": "Dear you,\n\n" + GOOD["letter"].split("\n\n", 1)[1]}, "greeting"),
    ({"letter": GOOD["letter"].replace("Kavu,\n\n", "Kavu, ")}, "greeting"),     # not on its own line
    ({"letter": GOOD["letter"] + "\n\nLove, Rohan"}, "signed"),
    ({"letter": GOOD["letter"] + "\n\nOne.\n\nTwo.\n\nThree."}, "too_many_paragraphs"),
    ({"signoff": "Always and forever and ever yours, my love, Rohan"}, "signoff_length"),
    ({"signoff": "Always yours"}, "signoff_name"),
    ({"letter": GOOD["letter"].replace("thank you", "**thank you**")}, "markup"),
    ({"letter": GOOD["letter"].replace("Sundays.", "Sundays. [memory here]")}, "markup"),
    ({"letter": GOOD["letter"] + " Call me on +91 98765 43210."}, "contact"),
])
def test_each_rule_is_caught(override, rule):
    assert rule in rules(**override)


def test_the_name_is_matched_as_a_word():
    assert "greeting" in rules(letter="Kavuncu,\n\n" + GOOD["letter"].split("\n\n", 1)[1])
    assert "greeting" not in rules(letter="My dear Kavya,\n\n" + GOOD["letter"].split("\n\n", 1)[1])


def test_findings_must_quote_the_draft():
    d = L.Letter.model_validate(GOOD)
    ok = L.Review(findings=[L.Finding(quote="Here’s to many   more Sundays", kind="invented", why="x")])
    assert L.review_issues(ok, d) == []                     # curly quotes and spacing don't matter
    bad = L.Review(findings=[L.Finding(quote="our trip to Goa", kind="invented", why="x")])
    assert [i.rule for i in L.review_issues(bad, d)] == ["quote_not_found"]


def test_the_step_is_registered():
    assert STEP_HANDLERS["texts"] is L.step


# ---- the step -----------------------------------------------------------------------------------------------------

@pytest.fixture
async def scripted(database):
    async with database.acquire() as conn:
        gift_id = await conn.fetchval(Q.create_gift, "hash", {})
        await conn.execute("UPDATE gifts SET sender_name = 'Rohan', recipient_name = 'Kavya', nickname = 'Kavu' "
                           "WHERE id = $1", gift_id)
        concept = await conn.fetchrow(Q.insert_concept, gift_id, 1, 0, 1, None, "journey", CONCEPT.model_dump(), {},
                                      None, "accepted")
        row = await O.start(conn, gift_id, concept["id"])
    await database.execute("UPDATE builds SET locked_by = 'me' WHERE id = $1", row["id"])
    ctx = O.StepContext(row["id"], BuildState.model_validate(row["state"]), owner="me")
    d = GiftDesign.model_validate(valid_design())
    n = len(d.scenes)
    ctx.state.design = d.model_dump(exclude={"scenes"})
    ctx.state.scenes, eds = [], {}
    for i, s in enumerate(d.scenes):
        scene = S.to_scene(S.SceneOut.model_validate(scene_answer(i, i == n - 1)), f"scene{i + 1}", "", s.signature)
        ctx.state.scenes.append(SceneState(index=i, design=s.model_dump(),
                                           script=scene.model_dump(mode="json", by_alias=True, exclude_none=True)))
        eds.update({k: e.model_dump() for k, e in S.lines_manifest(S.line_ids(i, s)).items()})
    ctx.state.texts = TextsState(manifest={"editables": eds})
    return ctx


CLEAN = {"findings": []}


async def test_a_good_letter_completes_the_manifest(scripted, monkeypatch):
    fake = FakeModel([GOOD, CLEAN])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await L.step(scripted)
    eds = scripted.state.texts.manifest["editables"]
    assert eds["letter"]["value"] == GOOD["letter"] and eds["letter"]["source"] == "drafted"
    assert eds["signoff"]["value"] == "Always yours, Rohan"
    assert "scene1.line1" in eds                                         # the lines are kept
    assert fake.calls[1]["model"] == "openai/gpt-oss-120b"               # the checker
    check = fake.calls[1]["messages"][0]["content"]
    assert "Leave out of the gift" in check and GOOD["letter"] in check  # it sees the brief and the draft
    director = fake.calls[0]["messages"][0]["content"]
    assert CONCEPT.scenes[0].text_on_screen[0] in director               # the Director sees what was on screen


async def test_a_bad_form_is_repaired_before_the_checker_sees_it(scripted, monkeypatch):
    fake = FakeModel([{**GOOD, "signoff": "Always yours"}, GOOD, CLEAN])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await L.step(scripted)
    assert "sender's name" in fake.calls[1]["messages"][-1]["content"]
    assert len(fake.calls) == 3


async def test_findings_become_a_revision(scripted, monkeypatch):
    invented = {"letter": GOOD["letter"].replace("Here's to many more Sundays.", "I still think of our trip to Goa."),
                "signoff": GOOD["signoff"]}
    finding = {"findings": [{"quote": "our trip to Goa", "kind": "invented", "why": "The brief never mentions Goa."}]}
    fake = FakeModel([invented, finding, GOOD, CLEAN])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await L.step(scripted)
    revise = fake.calls[2]["messages"][0]["content"]
    assert "A checker found" in revise and "our trip to Goa" in revise and "never mentions Goa" in revise
    assert scripted.state.texts.manifest["editables"]["letter"]["value"] == GOOD["letter"]


async def test_a_checker_that_misquotes_is_repaired(scripted, monkeypatch):
    misquote = {"findings": [{"quote": "a line that isn't there", "kind": "unsafe", "why": "x"}]}
    fake = FakeModel([GOOD, misquote, CLEAN])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await L.step(scripted)
    assert "quote its exact words" in fake.calls[2]["messages"][-1]["content"]
    assert "letter" in scripted.state.texts.manifest["editables"]


async def test_a_letter_that_stays_unfaithful_fails_the_build(scripted, monkeypatch):
    finding = {"findings": [{"quote": "Chennai Mail", "kind": "embellished", "why": "x"}]}
    fake = FakeModel([GOOD, finding] * (L.MAX_REVISIONS + 1))
    monkeypatch.setattr(llm_client, "complete_json", fake)
    with pytest.raises(O.BuildFailed, match="embellished"):
        await L.step(scripted)
    assert "letter" not in scripted.state.texts.manifest["editables"]


async def test_a_written_letter_survives_a_resume(scripted, monkeypatch):
    scripted.state.texts.manifest["editables"].update(L.editables(L.Letter.model_validate(GOOD)))
    fake = FakeModel([])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await L.step(scripted)
    assert fake.calls == []


async def test_the_assembled_gift_must_validate(scripted, monkeypatch):
    scripted.state.texts.manifest["editables"].pop("scene1.line1")      # a scene shows a text that no longer exists
    monkeypatch.setattr(llm_client, "complete_json", FakeModel([GOOD, CLEAN]))
    with pytest.raises(O.BuildFailed, match="doesn't validate"):
        await L.step(scripted)
