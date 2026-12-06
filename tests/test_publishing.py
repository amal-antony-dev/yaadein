"""M3a slice 6: package -> sender preview -> approve -> publish job. FICTIONAL data only (the hand-built gift).

The package step stores a publish-ready folder; the sender previews it behind their cookie; approving reserves the
link and returns the edit link ONCE (never stored: not in the database, the job or an event); the publish job
stores the files, marks the gift live and tells the sender; retries never publish twice; a job that gives up frees
the gift to be approved again; a lost edit link is replaced."""

import json
import shutil
from pathlib import Path

import pytest

from yaadein.builder import letter as L
from yaadein.builder import orchestrator as O
from yaadein.builder import package as PK
from yaadein.builder import verify as V
from yaadein.builder.state import BuildState, VerifyReport
from yaadein.core import published as P
from yaadein.core import storage
from yaadein.core.config import settings
from yaadein.core.db.repo import Q
from yaadein.deployer import publish as pub
from yaadein.deployer import worker as W
from test_builder_design import CONCEPT
from test_builder_letter import GOOD, scripted  # noqa: F401 (fixture)

GIFT = Path(__file__).parents[1] / "library" / "gifts" / "chennai-mail"
APPROVE = {"type": "publish", "title": "A gift for Kavu", "lock": "question", "question": "Where did we first meet?",
           "answers": ["Chennai Mail", "on the train"], "hint": "a train"}


@pytest.fixture
def fake_player(tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "storage_dir", tmp_path / "storage")
    monkeypatch.setattr(settings(), "publish_smoke_test", False)
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<html><head><title>Gift</title></head><body><script src="./assets/app.js"></script></body></html>')
    (dist / "assets" / "app.js").write_text("console.log('player')")
    (dist / "assets" / "app.js.map").write_text("{}")
    monkeypatch.setattr(pub, "build_player", lambda: (dist, "0.1.0+test"))
    monkeypatch.setattr(V, "_player", dist)
    return dist


# ---- package ------------------------------------------------------------------------------------------------------

async def test_the_package_step_stores_a_publish_ready_folder(scripted, fake_player, database):  # noqa: F811
    scripted.state.texts.manifest["editables"].update(L.editables(L.Letter.model_validate(GOOD)))
    scripted.state.report = VerifyReport(ok=True, screenshots=["builds/1/screens/phone-scene1.png"])
    await PK.step(scripted)
    pre = scripted.state.package
    assert pre == f"builds/{scripted.build_id}/package"
    folder = storage.local_path(pre)
    pub.check_gift(folder)                                                # the publisher accepts it as it is
    assert json.loads((folder / "report.json").read_text())["screenshots"] == ["builds/1/screens/phone-scene1.png"]
    assert (folder / "player" / "index.html").exists() and not (folder / "player" / "assets" / "app.js.map").exists()
    used = {r["ref"] for r in await database.fetch("SELECT ref FROM kit_uses WHERE build_id = $1", scripted.build_id)}
    assert {"kit:env/train_interior@2", "kit:prop/snack_packet@1", "kit:text/letter@1"} <= used
    await PK.step(scripted)                                               # packaging again never counts twice
    assert await database.fetchval("SELECT count(*) FROM kit_uses WHERE build_id = $1", scripted.build_id) == len(used)


async def test_the_package_carries_the_photos_the_gift_shows_as_web_copies(scripted, fake_player, database):  # noqa: F811
    """M5: a photo the scenes show goes into the package's media/ (resized, no metadata); the sender's preview serves
    it behind their cookie; the publisher accepts the folder."""
    from PIL import Image
    from yaadein.builder.verifier.component_test import sample_photo
    storage.put("uploads/x/big.jpg", sample_photo((2048, 1536)))
    row = await database.fetchrow(Q.insert_upload, scripted.state.gift_id, "photo", "uploads/x/big.jpg", None,
                                  "image/jpeg", 2048, 1536, None)
    scripted.state.scenes[0].script["props"].append({"id": "print", "use": "kit:prop/polaroid@1",
                                                     "at": "seat_left.table", "params": {"photo": "p1"}})
    scripted.state.texts.manifest["editables"].update(L.editables(L.Letter.model_validate(GOOD)))
    scripted.state.texts.manifest["photos"] = {"p1": {"file": "media/p1.jpg", "width": 1280, "height": 960}}
    scripted.state.texts.photo_uploads = {"p1": str(row["id"])}
    scripted.state.report = VerifyReport(ok=True)
    await PK.step(scripted)
    folder = storage.local_path(scripted.state.package)
    pub.check_gift(folder)
    img = Image.open(folder / "media" / "p1.jpg")
    assert img.size == (1280, 960) and not img.getexif()
    assert [f.name for f in (folder / "media").iterdir()] == ["p1.jpg"]          # only what the gift shows


async def test_an_unverified_gift_isnt_packaged(scripted, fake_player):  # noqa: F811
    scripted.state.report = VerifyReport(ok=False)
    with pytest.raises(O.BuildFailed, match="verification"):
        await PK.step(scripted)


# ---- preview and approval -----------------------------------------------------------------------------------------

@pytest.fixture
async def ready(client, database, fake_player):
    """A gift whose build is ready: its package holds the hand-built gift."""
    gift_id = (await client.post("/gifts")).json()["gift_id"]
    async with database.acquire() as conn:
        concept = await conn.fetchrow(Q.insert_concept, gift_id, 1, 0, 1, None, "journey", CONCEPT.model_dump(), {},
                                      None, "accepted")
        await conn.execute(Q.set_gift_stage, gift_id, "building")
        row = await O.start(conn, gift_id, concept["id"])
    pre = PK.prefix(row["id"])
    folder = storage.local_path(pre)
    folder.mkdir(parents=True)
    for f in ("scene.json", "manifest.json"):
        shutil.copy(GIFT / f, folder / f)
    PK._store_player(pre, fake_player)
    from yaadein.builder.state import TextsState
    texts = TextsState(manifest=json.loads((folder / "manifest.json").read_text()))
    state = BuildState.model_validate(row["state"]).model_copy(update={"package": pre, "step": "preview", "texts": texts})
    await database.execute("UPDATE builds SET status = 'ready', step = 'preview', state = $2 WHERE id = $1",
                           row["id"], state.model_dump(mode="json"))
    return gift_id


async def act(client, gift_id, action, key="key-0001"):
    return await client.post(f"/gifts/{gift_id}/actions", json={"idempotency_key": key, "action": action})


async def test_the_sender_previews_the_built_gift(client, ready, database):
    page = await client.get(f"/gifts/{ready}/preview/")
    assert page.status_code == 200 and "noindex" in page.text and page.headers["cache-control"] == "private, no-store"
    scene = await client.get(f"/gifts/{ready}/preview/gift/scene.json")
    assert scene.json()["scenes"][0]["id"] == "train"
    assert (await client.get(f"/gifts/{ready}/preview/assets/app.js")).status_code == 200
    assert (await client.get(f"/gifts/{ready}/preview/../scene.json")).status_code == 404
    pre = (await database.fetchrow(Q.latest_build, ready))["state"]["package"]
    storage.put(f"{pre}/media/p1.jpg", b"\xff\xd8photo")
    assert (await client.get(f"/gifts/{ready}/preview/gift/media/p1.jpg")).content == b"\xff\xd8photo"
    assert (await client.get(f"/gifts/{ready}/preview/gift/media/..%2Fscene.json")).status_code == 404
    snap = (await client.get(f"/gifts/{ready}")).json()
    assert snap["build"] == {"status": "ready", "step": "preview", "preview": f"/gifts/{ready}/preview/"}


async def test_only_the_sender_sees_the_preview(client, ready):
    client.cookies.clear()
    assert (await client.get(f"/gifts/{ready}/preview/")).status_code == 404


async def test_approving_reserves_the_link_and_shows_the_edit_link_once(client, ready, database):
    r = await act(client, ready, APPROVE)
    assert r.status_code == 200, r.text
    body = r.json()
    code = body["link"].rstrip("/").split("/")[-1]
    key = body["edit_link"].split("#key=")[1]
    row = await database.fetchrow(Q.load_published, code)
    assert row["status"] == "publishing" and str(row["gift_id"]) == ready
    assert P.check_edit_key(key, row["edit_key_hash"])
    assert P.check_answer("chennai  MAIL!", "question", row["lock_answers"])
    # the secrets exist nowhere in the database: not the answers, not the edit key
    dump = json.dumps([dict(r) for r in await database.fetch("SELECT kind, payload FROM jobs")], default=str)
    dump += json.dumps([dict(r) for r in await database.fetch("SELECT type, data FROM events")], default=str)
    dump += json.dumps(dict(row), default=str)
    assert key not in dump and "Chennai Mail" not in dump and "on the train" not in dump
    job = await database.fetchrow("SELECT kind, payload FROM jobs WHERE kind = 'publish'")
    assert job["payload"] == {"code": code, "build_id": job["payload"]["build_id"]}

    again = await act(client, ready, APPROVE)                                # the same request, repeated
    assert again.json() == {"ok": True, "duplicate": True}
    other = await act(client, ready, APPROVE, key="key-0002")
    assert other.status_code == 409 and "already published" in other.json()["detail"]


@pytest.mark.parametrize("change, says", [
    ({"lock": "password", "answers": ["short"]}, "6 characters"),
    ({"question": None}, "needs the question"),
    ({"reveal_at": "2026-12-24T00:00:00"}, "time zone"),
])
async def test_a_bad_lock_is_refused_gently(client, ready, change, says):
    r = await act(client, ready, {**APPROVE, **change})
    assert r.status_code == 409 and says in r.json()["detail"]


async def test_a_gift_still_building_cant_be_approved(client, ready, database):
    await database.execute("UPDATE builds SET status = 'running' WHERE gift_id = $1", ready)
    r = await act(client, ready, APPROVE)
    assert r.status_code == 409 and "isn't ready" in r.json()["detail"]


# ---- the publish job ----------------------------------------------------------------------------------------------

async def _job(database):
    return await database.fetchrow("SELECT * FROM jobs WHERE kind = 'publish' ORDER BY id DESC LIMIT 1")


async def test_the_job_publishes_and_tells_the_sender(client, ready, database):
    body = (await act(client, ready, APPROVE)).json()
    code = body["link"].rstrip("/").split("/")[-1]
    job = await _job(database)
    await W.handle_publish(job)
    await W.handle_publish(job)                                             # a retried job does nothing twice
    assert (await database.fetchrow(Q.load_published, code))["status"] == "live"
    assert (await database.fetchrow(Q.load_gift, job["gift_id"]))["stage"] == "published"
    events = await database.fetch("SELECT type, data FROM events WHERE gift_id = $1 AND type = 'gift.published'", job["gift_id"])
    assert len(events) == 1 and events[0]["data"]["link"] == body["link"]
    # the recipient can open it, and the sender's edit link works
    unlock = await client.post(f"/api/g/{code}/unlock", json={"answer": "on the train"})
    assert unlock.status_code == 200
    key = body["edit_link"].split("#key=")[1]
    assert (await client.get(f"/api/g/{code}/editables", headers={"X-Edit-Key": key})).status_code == 200
    snap = (await client.get(f"/gifts/{ready}")).json()
    assert snap["published"]["status"] == "live" and snap["published"]["link"] == body["link"]


async def test_a_failed_attempt_leaves_nothing_live_and_a_job_that_gives_up_frees_the_gift(client, ready, database,
                                                                                         monkeypatch):
    code = (await act(client, ready, APPROVE)).json()["link"].rstrip("/").split("/")[-1]
    job = await _job(database)

    def broken(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(pub, "store_files", broken)
    with pytest.raises(OSError):
        await W.handle_publish(job)
    assert (await database.fetchrow(Q.load_published, code))["status"] == "publishing"
    assert not storage.exists(P.prefix(code))
    await W.handle_failed(await _job(database))
    assert (await database.fetchrow(Q.load_published, code))["status"] == "failed"
    assert await database.fetchval("SELECT count(*) FROM events WHERE type = 'gift.publish_failed'") == 1
    assert (await act(client, ready, APPROVE, key="key-0003")).status_code == 200    # approve again


async def test_a_lost_edit_link_is_replaced(client, ready, database):
    first = (await act(client, ready, APPROVE)).json()
    code = first["link"].rstrip("/").split("/")[-1]
    r = await act(client, ready, {"type": "new_edit_link"}, key="key-0004")
    new_key = r.json()["edit_link"].split("#key=")[1]
    stored = (await database.fetchrow(Q.load_published, code))["edit_key_hash"]
    assert P.check_edit_key(new_key, stored) and not P.check_edit_key(first["edit_link"].split("#key=")[1], stored)


async def test_no_edit_link_before_approving(client, ready):
    r = await act(client, ready, {"type": "new_edit_link"})
    assert r.status_code == 409 and "isn't published" in r.json()["detail"]


# ---- editing texts before publishing --------------------------------------------------------------------------------

async def test_the_sender_edits_texts_before_publishing_and_the_preview_shows_them(client, ready, database):
    r = await act(client, ready, {"type": "edit_texts", "edits": {"train.line1": "Seat 42, and you."}})
    assert r.status_code == 200 and r.json()["editables"]["train.line1"] == "Seat 42, and you."
    shown = (await client.get(f"/gifts/{ready}/preview/gift/manifest.json")).json()
    assert shown["editables"]["train.line1"]["value"] == "Seat 42, and you."
    st = await database.fetchval("SELECT state FROM builds WHERE gift_id = $1", ready)
    assert st["texts"]["manifest"]["editables"]["train.line1"]["value"] == "Seat 42, and you."


@pytest.mark.parametrize("edits, says", [({"train.line1": "x" * 500}, "at most"), ({"nope": "x"}, "nope"),
                                         ({"train.line1": "see www.example.com"}, "links")])
async def test_pre_publish_edits_keep_to_the_limits(client, ready, edits, says):
    r = await act(client, ready, {"type": "edit_texts", "edits": edits})
    assert r.status_code == 409 and says in r.json()["detail"]


async def test_a_pre_publish_edit_the_safety_check_flags_is_refused(client, ready, monkeypatch):
    from yaadein.core import llm

    async def checker(model, system, messages, schema, **k):
        return llm.LLMResult(raw=json.dumps({"safe": False, "problems": ["train.line1: please write it kindly."]}),
                             seconds=0.1, tokens=10)
    monkeypatch.setattr(llm, "complete_json", checker)
    r = await act(client, ready, {"type": "edit_texts", "edits": {"train.line1": "something hurtful"}})
    assert r.status_code == 409 and "please write it kindly" in r.json()["detail"]


async def test_after_publishing_texts_change_through_the_edit_link(client, ready):
    await act(client, ready, APPROVE)
    r = await act(client, ready, {"type": "edit_texts", "edits": {"train.line1": "x"}}, key="key-0009")
    assert r.status_code == 409 and "edit link" in r.json()["detail"]


# ---- the finishing screens' routes ----------------------------------------------------------------------------------

async def test_the_finishing_page_and_the_texts_are_for_the_sender_only(client, ready):
    page = await client.get(f"/gifts/{ready}/finish")
    assert page.status_code == 200 and "/static/finish/finish.js" in page.text and page.headers["cache-control"] == "private, no-store"
    texts = (await client.get(f"/gifts/{ready}/texts")).json()["texts"]
    assert [t["id"] for t in texts][:2] == ["train.line1", "train.line2"] and texts[-1]["id"] == "signoff"
    assert texts[0]["scene"] == 1 and texts[-1]["scene"] is None
    line = next(t for t in texts if t["id"] == "train.line1")
    assert line["value"].startswith("Chennai Mail") and line["max_chars"] == 60 and line["kind"] == "short-text"
    client.cookies.clear()
    assert (await client.get(f"/gifts/{ready}/finish")).status_code == 404
    assert (await client.get(f"/gifts/{ready}/texts")).status_code == 404


async def test_no_texts_before_the_gift_is_built(client, ready, database):
    await database.execute("UPDATE builds SET status = 'running' WHERE gift_id = $1", ready)
    assert (await client.get(f"/gifts/{ready}/texts")).status_code == 404
