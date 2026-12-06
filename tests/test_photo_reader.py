"""The photo reader (M5 slice 2), with a fake vision model: after an upload it suggests a caption, a memory and a
description in the background; code checks the reply; the sender's page gets the suggestion (event and snapshot);
nothing is used as the caption until the sender says so; the description reaches the gift brief. Photos: made up,
drawn in code. FICTIONAL data only."""

import asyncio
import json
import uuid

import pytest

from yaadein.builder.verifier.component_test import sample_photo
from yaadein.concepts.brief import load_brief
from yaadein.core import llm
from yaadein.core.config import settings
from yaadein.core.db import pool as db
from yaadein.core.llm import LLMResult
from yaadein.intake import photos as photo_proc
from yaadein.intake import vision
from test_intake_api import act, no_real_model, start  # noqa: F401 (fixture)

GOOD = {"description": "A sunset over the sea behind low hills, light on the water", "caption": "Sunset by the water",
        "memory": None}


class FakeVision:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    async def __call__(self, model, system, messages, schema, **kw):
        self.calls.append({"model": model, "messages": messages})
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return LLMResult(raw=json.dumps(r), seconds=0.1, tokens=100)


@pytest.fixture
def storage_tmp(monkeypatch, tmp_path):
    monkeypatch.setattr(settings(), "storage_dir", tmp_path / "storage")


async def at_photos(client) -> str:
    gid = await start(client)
    prompt_id = (await client.get(f"/gifts/{gid}")).json()["pending"]["id"]
    r = await act(client, gid, {"type": "done", "prompt_id": prompt_id})
    assert r.status_code == 200, r.text
    assert (await client.get(f"/gifts/{gid}")).json()["phase"] == "photos"
    return gid


async def upload(client, gid) -> dict:
    r = await client.post(f"/gifts/{gid}/uploads", files={"file": ("p.jpg", sample_photo((800, 600)), "image/jpeg")})
    assert r.status_code == 201, r.text
    await asyncio.gather(*list(vision._running))          # let the background suggestion finish
    return r.json()


async def test_a_photo_gets_a_suggestion_the_sender_can_use_or_ignore(client, storage_tmp, monkeypatch):
    fake = FakeVision([GOOD])
    monkeypatch.setattr(llm, "complete_json", fake)
    gid = await at_photos(client)
    photo = await upload(client, gid)
    assert photo["suggestion"] is None                                    # the upload didn't wait for the model
    sent = fake.calls[0]["messages"][0]
    assert sent["images"][0][:3] == b"\xff\xd8\xff" and len(sent["images"][0]) < 100_000   # the small thumbnail only
    snap = (await client.get(f"/gifts/{gid}")).json()
    p = snap["photos"][0]
    assert p["suggestion"] == {"caption": "Sunset by the water", "memory_seq": None, "memory_label": None}
    assert p["caption"] is None                                           # a suggestion, not the caption
    events = await db.fetch("SELECT type, data FROM events WHERE gift_id = $1 AND type = 'photo.suggested'",
                            uuid.UUID(gid))
    assert len(events) == 1 and "description" not in json.dumps(events[0]["data"])   # the page gets what it shows
    async with db.acquire() as conn:
        brief = await load_brief(conn, uuid.UUID(gid))
    assert "seen by a model, not the sender's words: A sunset over the sea" in brief.text


async def test_a_reply_that_breaks_the_rules_is_repaired_once_then_dropped(client, storage_tmp, monkeypatch):
    bad = {**GOOD, "caption": "🌅 " + "x" * 80, "memory": 99}
    fake = FakeVision([bad, GOOD])
    monkeypatch.setattr(llm, "complete_json", fake)
    gid = await at_photos(client)
    await upload(client, gid)
    repair = fake.calls[1]["messages"][-1]["content"]
    assert "at most 60" in repair and "plain words only" in repair and "99 isn't one of the told memories" in repair
    assert (await client.get(f"/gifts/{gid}")).json()["photos"][0]["suggestion"]["caption"] == GOOD["caption"]

    monkeypatch.setattr(llm, "complete_json", FakeVision([bad, bad]))
    await upload(client, gid)
    assert (await client.get(f"/gifts/{gid}")).json()["photos"][1]["suggestion"] is None


async def test_no_model_no_suggestion_and_the_upload_still_works(client, storage_tmp, monkeypatch):
    monkeypatch.setattr(llm, "complete_json", FakeVision([llm.LLMError("down")]))
    gid = await at_photos(client)
    await upload(client, gid)
    assert (await client.get(f"/gifts/{gid}")).json()["photos"][0]["suggestion"] is None


async def test_suggestions_can_be_turned_off(client, storage_tmp, monkeypatch):
    fake = FakeVision([GOOD])
    monkeypatch.setattr(llm, "complete_json", fake)
    monkeypatch.setattr(settings(), "photo_suggestions", False)
    gid = await at_photos(client)
    await upload(client, gid)
    assert fake.calls == []


def test_the_rules():
    memories = {3: "the train journey"}
    assert vision.issues(vision.Suggestion(**{**GOOD, "memory": 3}), memories, ["Kavya"]) == []
    named = vision.Suggestion(**{**GOOD, "caption": "Kavya by the sea"})
    assert vision.issues(named, memories, ["Kavya"]) == ["never name anyone: describe what is visible"]
    assert vision.issues(vision.Suggestion(**{**GOOD, "caption": "see https://x.y"}), memories, [])
    assert vision.issues(vision.Suggestion(**{**GOOD, "description": ""}), memories, [])


def test_a_heic_file_is_named_when_it_cant_be_read(monkeypatch):
    monkeypatch.setattr(photo_proc, "HEIC", False)
    fake_heic = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 64
    with pytest.raises(photo_proc.PhotoError, match="HEIC"):
        photo_proc.process(fake_heic)


def test_heic_photos_are_read_when_pillow_heif_is_installed():
    pillow_heif = pytest.importorskip("pillow_heif")
    import io
    from PIL import Image
    img = Image.open(io.BytesIO(sample_photo((640, 480))))
    out = io.BytesIO()
    pillow_heif.from_pillow(img).save(out, quality=80)
    p = photo_proc.process(out.getvalue())
    assert (p.width, p.height) == (640, 480) and p.image[:3] == b"\xff\xd8\xff"
