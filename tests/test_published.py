"""Publishing and the recipient API (DESIGN.md §4.5, §5): the lock is checked on the server, content is gated by
the lock and the reveal time, unlocking is rate-limited, the sender edits texts with the edit key, deleting removes
everything. The player build is replaced by a tiny stand-in here (the real build is covered in tests/e2e)."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from yaadein.core import published as P
from yaadein.core.config import settings
from yaadein.core.schemas.scene import Editable, Manifest
from yaadein.deployer import publish as pub

GIFT = Path(__file__).parents[1] / "library" / "gifts" / "chennai-mail"
QUESTION = pub.Lock("question", ["Chennai Mail", "on the train"], "Where did we first meet?", "Two words")


@pytest.fixture
def fake_player(tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "storage_dir", tmp_path / "storage")
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<html><head><title>Gift</title></head><body><script src="./assets/app.js"></script></body></html>')
    (dist / "assets" / "app.js").write_text("console.log('player')")
    (dist / "assets" / "app.js.map").write_text("{}")
    monkeypatch.setattr(pub, "build_player", lambda: (dist, "0.1.0+test"))


async def _publish(lock=QUESTION, reveal_at=None, source=GIFT):
    return await pub.publish(source, title="A gift for Kavu", lock=lock, reveal_at=reveal_at, base_url=None)


async def _unlock(client, code, answer="chennai mail"):
    return await client.post(f"/api/g/{code}/unlock", json={"answer": answer})


async def _token(client, code):
    r = await _unlock(client, code)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _manifest() -> dict:
    return json.loads((GIFT / "manifest.json").read_text())


def _key(p: pub.Published) -> dict:
    return {"X-Edit-Key": p.edit_link.split("#key=")[1]}


# ---- the lock and the content -------------------------------------------------------------------------------------

async def test_the_page_shows_only_public_information(client, fake_player):
    p = await _publish()
    r = await client.get(f"/g/{p.code}/")
    assert r.status_code == 200
    page = r.text
    assert "<title>A gift for Kavu</title>" in page and "Where did we first meet?" in page and "og:image" in page
    manifest = json.loads((GIFT / "manifest.json").read_text())
    for e in manifest["editables"].values():   # no personal text before unlocking
        assert e["value"][:20] not in page
    assert "Chennai Mail" not in page.replace("Where did we first meet?", "")   # not even the answer
    assert (await client.get(f"/g/{p.code}/assets/app.js")).status_code == 200
    assert (await client.get(f"/g/{p.code}/assets/app.js.map")).status_code == 404   # source maps stay with us
    assert (await client.get(f"/g/{p.code}/preview.png")).headers["content-type"] == "image/png"
    for private in ("scene.json", "manifest.json", "../manifest.json", "public.json"):
        assert (await client.get(f"/g/{p.code}/{private}")).status_code in (404, 308)   # never served


async def test_content_needs_the_right_answer(client, fake_player):
    p = await _publish()
    assert (await client.get(f"/api/g/{p.code}/content")).status_code == 401
    assert (await client.get(f"/api/g/{p.code}/content", headers={"Authorization": "Bearer 99999999999.forged"})).status_code == 401
    r = await _unlock(client, p.code, "Mumbai")
    assert r.status_code == 401 and r.json()["tries_left"] == 4
    for answer in ("Chennai Mail", "  the chennai-mail!! ".replace("the ", ""), "ON THE TRAIN"):
        assert (await _unlock(client, p.code, answer)).status_code == 200, answer
    r = await client.get(f"/api/g/{p.code}/content", headers=await _token(client, p.code))
    assert r.status_code == 200
    sent = r.json()["manifest"]["editables"]
    assert {k: e["value"] for k, e in sent.items()} == {k: e["value"] for k, e in _manifest()["editables"].items()}
    assert not any("source" in e for e in sent.values())   # where a text came from stays with us
    assert r.json()["scene"]["scenes"][0]["id"] == "train"
    assert r.headers["cache-control"] == "no-store"


async def test_a_token_only_opens_its_own_gift(client, fake_player):
    a, b = await _publish(), await _publish()
    r = await client.get(f"/api/g/{b.code}/content", headers=await _token(client, a.code))
    assert r.status_code == 401


async def test_a_password_lock_is_exact(client, fake_player):
    p = await _publish(pub.Lock("password", ["Kavu-2019"]))
    assert (await _unlock(client, p.code, "kavu-2019")).status_code == 401
    assert (await _unlock(client, p.code, " Kavu-2019 ")).status_code == 200


async def test_unlocking_is_rate_limited(client, fake_player):
    p = await _publish()
    for _ in range(5):
        assert (await _unlock(client, p.code, "wrong")).status_code == 401
    r = await _unlock(client, p.code, "Chennai Mail")   # even the right answer waits now
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


async def test_nothing_opens_before_the_reveal_time(client, fake_player):
    later = datetime.now(timezone.utc) + timedelta(days=2)
    p = await _publish(reveal_at=later)
    page = (await client.get(f"/g/{p.code}/")).text
    assert later.isoformat()[:16] in page
    r = await _unlock(client, p.code)
    assert r.status_code == 403 and r.json()["reveal_at"]
    token, _ = P.new_token(p.code)   # even a valid token can't fetch content early
    assert (await client.get(f"/api/g/{p.code}/content", headers={"Authorization": f"Bearer {token}"})).status_code == 403


async def test_unknown_codes_are_not_found(client, fake_player):
    assert (await client.get("/g/abcdefghjk/")).status_code == 404
    assert (await client.get("/g/../../etc/")).status_code == 404
    assert (await _unlock(client, "abcdefghjk")).status_code == 404


async def test_media_is_served_by_signed_url_only(client, fake_player, tmp_path):
    src = tmp_path / "gift"
    (src / "media").mkdir(parents=True)
    for f in ("scene.json", "manifest.json"):
        (src / f).write_text((GIFT / f).read_text())
    (src / "media" / "photo-1.jpg").write_bytes(b"\xff\xd8 not really a jpeg")
    p = await _publish(source=src)
    media = (await client.get(f"/api/g/{p.code}/content", headers=await _token(client, p.code))).json()["media"]
    url = media["photo-1.jpg"]
    assert (await client.get(url)).content.endswith(b"not really a jpeg")
    assert (await client.get(url.split("?")[0])).status_code == 404
    assert (await client.get(url.replace("sig=", "sig=x"))).status_code == 404


# ---- the sender's edit link ---------------------------------------------------------------------------------------

async def test_the_sender_edits_texts_and_recipients_see_them(client, fake_player):
    p = await _publish()
    assert (await client.get(f"/api/g/{p.code}/editables")).status_code == 404
    assert (await client.get(f"/api/g/{p.code}/editables", headers={"X-Edit-Key": "guess"})).status_code == 404
    r = await client.get(f"/api/g/{p.code}/editables", headers=_key(p))
    assert r.status_code == 200 and r.json()["editables"]["signoff"]["max_chars"] == 40
    r = await client.patch(f"/api/g/{p.code}/editables", headers=_key(p), json={"edits": {"signoff": "  Yours,   always  "}})
    assert r.status_code == 200 and r.json()["editables"]["signoff"]["value"] == "Yours, always"
    content = (await client.get(f"/api/g/{p.code}/content", headers=await _token(client, p.code))).json()
    assert content["manifest"]["editables"]["signoff"]["value"] == "Yours, always"


@pytest.mark.parametrize("edits, says", [
    ({"signoff": "x" * 41}, "at most 40 characters"),
    ({"signoff": "   "}, "can't be empty"),
    ({"train.line1": "one\ntwo\nthree"}, None),                     # short texts are one line: newlines become spaces
    ({"letter": "a\n" * 30 + "visit www.example.com"}, "links"),
    ({"nope.line1": "hi"}, "aren't in the gift"),
    ({}, "nothing to change"),
])
async def test_edits_keep_to_the_limits(client, fake_player, edits, says):
    p = await _publish()
    r = await client.patch(f"/api/g/{p.code}/editables", headers=_key(p), json={"edits": edits})
    if says is None:
        assert r.status_code == 200 and r.json()["editables"]["train.line1"]["value"] == "one two three"
    else:
        assert r.status_code == 422 and says in r.json()["detail"]


def test_line_limits():
    e = Editable(value="x", kind="long-text", max_chars=100, max_lines=2, source="drafted")
    with pytest.raises(P.EditRejected, match="at most 2 lines"):
        P.clean_edit("letter", "a\nb\nc", e)
    assert P.apply_edits(Manifest(editables={"a.b": e}), {"a.b": "a\nb"}).editables["a.b"].value == "a\nb"


async def test_the_sender_can_delete_the_gift(client, fake_player):
    p = await _publish()
    folder = settings().storage_dir / P.prefix(p.code)
    assert folder.exists()
    assert (await client.delete(f"/api/g/{p.code}", headers={"X-Edit-Key": "guess"})).status_code == 404
    assert (await client.delete(f"/api/g/{p.code}", headers=_key(p))).status_code == 204
    assert not folder.exists()
    assert (await client.get(f"/g/{p.code}/")).status_code == 410
    assert (await _unlock(client, p.code)).status_code == 410
    row = await client.get(f"/api/g/{p.code}/editables", headers=_key(p))
    assert row.status_code == 410


# ---- publishing ---------------------------------------------------------------------------------------------------

async def test_publishing_refuses_a_bad_gift_and_leaves_nothing(client, fake_player, tmp_path):
    src = tmp_path / "bad"
    src.mkdir()
    (src / "scene.json").write_text((GIFT / "scene.json").read_text().replace("kit:prop/desk_lamp@1", "kit:prop/desk_lamp@9"))
    (src / "manifest.json").write_text((GIFT / "manifest.json").read_text())
    with pytest.raises(pub.PublishFailed, match="doesn't validate"):
        await _publish(source=src)
    assert not (settings().storage_dir / "published").exists()


async def test_a_failed_smoke_test_rolls_back(client, fake_player, database):
    with pytest.raises(pub.PublishFailed, match="isn't reachable"):
        await pub.publish(GIFT, title="A gift", lock=QUESTION, base_url="http://127.0.0.1:9")
    assert not list((settings().storage_dir / "published").iterdir())
    assert await database.fetchval("SELECT count(*) FROM published_gifts") == 0


@pytest.mark.parametrize("lock, says", [
    (pub.Lock("question", ["x"], None), "needs the question"),
    (pub.Lock("question", ["  ", "!!"], "Where?"), "at least one answer"),
    (pub.Lock("password", ["short"]), "at least 6"),
])
async def test_locks_must_be_complete(fake_player, lock, says):
    with pytest.raises(pub.PublishFailed, match=says):
        await _publish(lock=lock)


def test_the_preview_shows_the_title_only():
    png = pub.preview_image("A gift for you", ["#14213d", "#fca311", "#f1e9da"])
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) < 200_000


async def test_an_edit_the_safety_check_flags_is_refused_kindly(client, fake_player, monkeypatch, database):
    from yaadein.core import llm
    calls = []

    async def checker(model, system, messages, schema, **k):
        calls.append(messages[0]["content"])
        safe = "hate" not in messages[0]["content"]
        return llm.LLMResult(raw=json.dumps({"safe": safe, "problems": [] if safe else
                                             ["train.line1: this reads as hateful; please write it differently."]}),
                             seconds=0.1, tokens=50)
    monkeypatch.setattr(llm, "complete_json", checker)
    p = await _publish()
    r = await client.patch(f"/api/g/{p.code}/editables", headers=_key(p), json={"edits": {"train.line1": "I hate everyone"}})
    assert r.status_code == 422 and "please write it differently" in r.json()["detail"]
    assert calls == ["[train.line1] I hate everyone"]                          # only the changed text is checked
    r = await client.patch(f"/api/g/{p.code}/editables", headers=_key(p), json={"edits": {"train.line1": "Seat 42, and you."}})
    assert r.status_code == 200


async def test_without_a_safety_model_the_senders_edit_still_goes_through(client, fake_player, database):
    p = await _publish()                                   # the test guard makes every model unavailable
    r = await client.patch(f"/api/g/{p.code}/editables", headers=_key(p), json={"edits": {"train.line1": "Seat 42."}})
    assert r.status_code == 200
