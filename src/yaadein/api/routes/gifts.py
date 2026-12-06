"""Sender endpoints for making a gift (intake and concepts).

    POST   /gifts                              start a gift (sets the session cookie)
    GET    /gifts/{id}                         snapshot: state, conversation, photos (page load / resume)
    GET    /gifts/{id}/events                  SSE stream: questions, prompts, progress ...
    POST   /gifts/{id}/actions                 every state-machine step, {idempotency_key, action} -> 200
    POST   /gifts/{id}/uploads                 add a photo (max 15)
    DELETE /gifts/{id}/uploads/{upload_id}     remove a photo
    GET    /gifts/{id}/uploads/{upload_id}/thumb   small preview for the sender's page
    GET    /gifts/{id}/preview/                the built gift, played as the recipient will see it (no lock)

Approving and publishing are actions too (`publish`, `new_edit_link`): their response carries the gift link and
the private edit link, which is shown only there (never stored, never in an event).
"""

import asyncio
import json
import logging
import mimetypes
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from sse_starlette.sse import EventSourceResponse

from yaadein.api.auth import new_token, require_sender, set_session_cookie
from yaadein.core import llm, storage
from yaadein.core.config import settings
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q
from yaadein.core.events import add_event, hub
from yaadein.core.schemas import events as E
from yaadein.concepts import service as concepts
from yaadein.concepts.machine import ConceptState
from yaadein.core.gifts import ActionRejected, Busy
from yaadein.core.published import SAFE_MEDIA
from yaadein.core.schemas.actions import CONCEPT_ACTIONS, PUBLISH_ACTIONS, ActionIn
from yaadein.deployer import service as publishing
from yaadein.intake import photos as photo_proc
from yaadein.intake import vision
from yaadein.intake import service as intake
from yaadein.intake.machine import IntakeState

log = logging.getLogger(__name__)
router = APIRouter(prefix="/gifts")


@router.post("", status_code=201)
async def create_gift(response: Response):
    token, token_hash = new_token()
    gift_id = await db.fetchval(Q.create_gift, token_hash, IntakeState().to_json())
    set_session_cookie(response, gift_id, token)
    return {"gift_id": str(gift_id)}


@router.get("/{gift_id}")
async def snapshot(gift_id: UUID = Depends(require_sender)):
    async with db.acquire() as conn:
        gift = await conn.fetchrow(Q.load_gift, gift_id)
        answers = await conn.fetch(Q.list_answers, gift_id)
        photos = await conn.fetch(Q.list_photos, gift_id)
        last_seq = await conn.fetchval(Q.last_event_seq, gift_id)
        state = IntakeState.from_json(gift["machine"])
        photos_prompt = None
        if state.phase in ("photos", "avoid"):
            photos_prompt = intake.photos_prompt(gift, await intake.load_snapshot(conn, gift, state))
        concept_stage = await _concept_snapshot(conn, gift) if gift["stage"] != "intake" else None
        build = await conn.fetchrow(Q.latest_build, gift_id) if gift["stage"] in ("building", "published") else None
        published = await conn.fetchrow(Q.published_of_gift, gift_id)
    seq_of = {a["id"]: a["seq"] for a in answers}
    return {
        "gift_id": str(gift_id), "stage": gift["stage"], "phase": state.phase,
        "basics": intake.basics_of(gift) if gift["sender_name"] else None,
        "pending": state.pending.__dict__ if state.pending else None,
        "conversation": [{"seq": a["seq"], "question": a["question"], "answer": a["answer"],
                          "tapped": a["tapped"], "skipped": a["skipped"], "slot": a["slot"]} for a in answers],
        "photos": [_photo_json(gift_id, p, seq_of, _memories(photos_prompt)) for p in photos],
        "photos_prompt": photos_prompt,
        "concepts": concept_stage,
        "build": {"status": build["status"], "step": build["step"],
                  "preview": f"/gifts/{gift_id}/preview/" if build["state"].get("package") else None} if build else None,
        "published": {"status": published["status"], "title": published["title"],
                      "link": f"{settings().public_base_url.rstrip('/')}/g/{published['code']}/"} if published else None,
        "last_event_seq": last_seq,
    }


@router.post("/{gift_id}/actions")
async def act(body: ActionIn, gift_id: UUID = Depends(require_sender)):
    """The step is complete when this returns (200); what comes next arrives over the event stream."""
    out: dict = {}
    try:
        if isinstance(body.action, PUBLISH_ACTIONS):
            duplicate, out = await publishing.apply_action(gift_id, body.idempotency_key, body.action)
        else:
            stage = concepts if isinstance(body.action, CONCEPT_ACTIONS) else intake
            duplicate = await stage.apply_action(gift_id, body.idempotency_key, body.action)
    except ActionRejected as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    except Busy as e:
        raise HTTPException(status_code=409, detail=str(e), headers={"Retry-After": "3"}) from None
    except llm.LLMBusy:
        raise HTTPException(status_code=503, detail="Lots of people are making gifts right now. "
                            "Please try again in a moment.", headers={"Retry-After": "20"}) from None
    except llm.LLMError:
        log.exception("model call failed for gift %s", gift_id)
        raise HTTPException(status_code=503, detail="Something went wrong on our side. Please try again.") from None
    return {"ok": True, "duplicate": duplicate, **out}


@router.post("/{gift_id}/uploads", status_code=201)
async def upload(file: UploadFile = File(...), gift_id: UUID = Depends(require_sender)):
    data = await file.read(photo_proc.MAX_BYTES + 1)
    try:
        processed = await asyncio.to_thread(photo_proc.process, data)
    except photo_proc.PhotoError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    async with db.acquire() as conn, conn.transaction():
        gift = await conn.fetchrow(Q.load_gift_for_update, gift_id)
        state = IntakeState.from_json(gift["machine"])
        if state.phase not in ("photos", "avoid"):
            raise HTTPException(status_code=409, detail="Photos can be added after the interview.")
        if await conn.fetchval(Q.count_photos, gift_id) >= intake.MAX_PHOTOS:
            raise HTTPException(status_code=409, detail=f"You can add up to {intake.MAX_PHOTOS} photos.")
        uid = uuid4()
        key, thumb_key = f"gifts/{gift_id}/photos/{uid}.jpg", f"gifts/{gift_id}/photos/{uid}.thumb.jpg"
        await asyncio.to_thread(storage.put, key, processed.image)
        await asyncio.to_thread(storage.put, thumb_key, processed.thumb)
        row = await conn.fetchrow(Q.insert_upload, gift_id, "photo", key, thumb_key, "image/jpeg",
                                  processed.width, processed.height, processed.taken_at)
        photo = _photo_json(gift_id, row, {})
        await add_event(conn, gift_id, E.PHOTO_ADDED, {"photo": photo})
        memories = _memories(intake.photos_prompt(gift, await intake.load_snapshot(conn, gift, state)))
    if settings().photo_suggestions:   # after the commit, in the background: the upload never waits for a model
        vision.start(gift_id, row["id"], memories,
                     [gift[k] for k in ("sender_name", "recipient_name", "nickname") if gift[k]])
    return photo


@router.delete("/{gift_id}/uploads/{upload_id}", status_code=204)
async def delete_upload(upload_id: UUID, gift_id: UUID = Depends(require_sender)):
    async with db.acquire() as conn, conn.transaction():
        if not await conn.fetchval(Q.soft_delete_upload, upload_id, gift_id):
            raise HTTPException(status_code=404, detail="Photo not found.")
        await conn.execute(Q.delete_upload_facts, upload_id)
        await add_event(conn, gift_id, E.PHOTO_REMOVED, {"photo_id": str(upload_id)})


@router.get("/{gift_id}/uploads/{upload_id}/thumb")
async def thumb(upload_id: UUID, gift_id: UUID = Depends(require_sender)):
    key = await db.fetchval("SELECT thumb_key FROM uploads WHERE id = $1 AND gift_id = $2 AND deleted_at IS NULL",
                                upload_id, gift_id)
    if not key:
        raise HTTPException(status_code=404)
    return Response(await asyncio.to_thread(storage.get, key), media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=3600"})


@router.get("/{gift_id}/events")
async def events(request: Request, after: int = 0, gift_id: UUID = Depends(require_sender)):
    last = int(request.headers.get("last-event-id") or after)   # Last-Event-ID is sent on reconnect

    async def stream():
        nonlocal last
        wake = hub.subscribe(gift_id)   # subscribe BEFORE reading, so nothing slips between read and wait
        try:
            while True:
                wake.clear()
                try:
                    rows = await db.fetch(Q.events_after, gift_id, last)
                except db.DBBusy:
                    rows = []
                    wake.set()   # try again shortly instead of dropping the stream
                    await asyncio.sleep(1)
                for ev in rows:
                    last = ev["seq"]
                    yield {"id": str(ev["seq"]), "event": ev["type"], "data": _json(ev["data"])}
                if await request.is_disconnected():
                    return
                try:
                    await asyncio.wait_for(wake.wait(), timeout=30)
                except TimeoutError:
                    pass   # re-check the DB anyway; pings keep the connection alive
        finally:
            hub.unsubscribe(gift_id, wake)

    return EventSourceResponse(stream(), ping=15)


async def _concept_snapshot(conn, gift) -> dict:
    """The concept stage for page load / resume: state, the current round's cards, and the chosen idea's versions."""
    state = ConceptState.from_json(gift["concepts_machine"])
    t = concepts.texts(gift["language"])
    pending = None
    if state.phase in ("target", "vibe"):
        choices = t["target_options"] if state.phase == "target" else t["vibe_options"]
        pending = {"id": state.prompt_id, "kind": state.phase, "text": t[state.phase],
                   "options": [c["label"] for c in choices], "choices": choices}
    cards = [concepts.concept_json(r) for r in await conn.fetch(Q.round_concepts, gift["id"], state.round)] \
        if state.round else []
    versions = []
    if state.chosen_id:
        chosen = await conn.fetchrow(Q.get_concept, state.chosen_id, gift["id"])
        versions = [concepts.concept_json(r)
                    for r in await conn.fetch(Q.lineage, gift["id"], chosen["round"], chosen["slot"])]
    return {"phase": state.phase, "target": state.target, "vibe": state.vibe, "round": state.round,
            "working": state.working, "chosen_id": state.chosen_id, "pending": pending, "cards": cards,
            "versions": versions, "tweaks": t["tweaks"],
            "text": {"generating": t["generating"], "ready": t["ready"], "refining": t["refining"],
                     "accepted": t["accepted"]}}


def _photo_json(gift_id: UUID, p, seq_of: dict, memories: dict[int, str] | None = None) -> dict:
    return {"id": str(p["id"]), "caption": p["caption"], "linked_answer_seq": seq_of.get(p["linked_answer_id"]),
            "width": p["width"], "height": p["height"],
            "taken_at": p["taken_at"].isoformat() if p["taken_at"] else None,
            "thumb_url": f"/gifts/{gift_id}/uploads/{p['id']}/thumb",
            **vision.public(p["suggestion"], memories or {})}


def _memories(prompt: dict | None) -> dict[int, str]:
    """The told memories photos can be linked to: seq -> label (from the photo step's prompt)."""
    return {m["seq"]: m["label"] for m in (prompt or {}).get("memories", [])}


def _json(data) -> str:
    import json
    return json.dumps(data, ensure_ascii=False)


# ---- the sender's preview -----------------------------------------------------------------------------------------
# The packaged gift (builder/package.py) in its own player build, with the sender's cookie (path /gifts/<id>) and
# no lock. The player loads gift/scene.json and gift/manifest.json next to itself, like in local development.

PREVIEW_FILES = {"gift/scene.json": "scene.json", "gift/manifest.json": "manifest.json"}
PRIVATE = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex", "X-Content-Type-Options": "nosniff"}


@router.get("/{gift_id}/preview", include_in_schema=False)
async def preview_root(gift_id: UUID = Depends(require_sender)):
    return RedirectResponse(f"/gifts/{gift_id}/preview/", status_code=308)


@router.get("/{gift_id}/preview/{path:path}", include_in_schema=False)
async def preview(path: str, gift_id: UUID = Depends(require_sender)):
    build = await db.fetchrow(Q.latest_build, gift_id)
    pre = build["state"].get("package") if build is not None else None
    if not pre:
        raise HTTPException(status_code=404, detail="Your gift isn't ready to preview yet.")
    if ".." in path or path.startswith("/"):
        raise HTTPException(status_code=404)
    if path in ("", "index.html"):
        page = (await asyncio.to_thread(storage.get, f"{pre}/player/index.html")).decode()
        return HTMLResponse(page.replace("</head>", '<meta name="robots" content="noindex"></head>', 1), headers=PRIVATE)
    if path in PREVIEW_FILES:
        key = f"{pre}/{PREVIEW_FILES[path]}"
    elif path.startswith("gift/media/") and SAFE_MEDIA.match(path.removeprefix("gift/media/")):
        key = f"{pre}/media/{path.removeprefix('gift/media/')}"     # the sender's photos, for their own preview
    else:
        key = f"{pre}/player/{path}"
    if not storage.exists(key):
        raise HTTPException(status_code=404)
    return FileResponse(storage.local_path(key), media_type=mimetypes.guess_type(path)[0], headers=PRIVATE)


# ---- the sender's finishing screens (half 2 of the sender app: plain HTML, static/finish/) --------------------------
# Served under /gifts/<id>/ so the sender's cookie comes along; its CSS and JS are plain static files.

FINISH = Path(__file__).parents[1] / "static" / "finish" / "index.html"


MAKE = Path(__file__).parents[1] / "static" / "make" / "index.html"


@router.get("/{gift_id}/make", include_in_schema=False)
async def make(gift_id: UUID = Depends(require_sender)):
    return HTMLResponse(MAKE.read_text(), headers=PRIVATE)


@router.get("/{gift_id}/finish", include_in_schema=False)
async def finish(gift_id: UUID = Depends(require_sender)):
    return HTMLResponse(FINISH.read_text(), headers=PRIVATE)


@router.get("/{gift_id}/texts")
async def texts(gift_id: UUID = Depends(require_sender)):
    """The gift's texts with their limits, while the built gift waits for approval (after publishing: the edit link)."""
    build = await db.fetchrow(Q.latest_build, gift_id)
    manifest = ((build["state"].get("texts") or {}).get("manifest") if build else None) or {}
    if not build or build["status"] != "ready" or not manifest.get("editables"):
        raise HTTPException(status_code=404, detail="Your gift's texts aren't ready yet.")
    eds = manifest["editables"]
    order: dict[str, int | None] = {}   # text id -> its scene number (None: the ending), in the order they're seen
    try:
        script = json.loads(await asyncio.to_thread(storage.get, f"{build['state']['package']}/scene.json"))
        photos = manifest.get("photos") or {}
        for n, scene in enumerate(script["scenes"], 1):
            for cue in scene["timeline"]:
                if cue.get("do") == "show" and cue.get("text") in eds:
                    order.setdefault(cue["text"], n)
            for prop in scene.get("props", []):      # a photo's caption belongs to the scene that shows the photo
                for k, v in (prop.get("params") or {}).items():
                    caption = (photos.get(v) or {}).get("caption") if (k == "photo" or k.startswith("photo_")) else None
                    if caption in eds:
                        order.setdefault(caption, n)
        for key in ("text", "then"):
            if (script.get("ending") or {}).get(key) in eds:
                order.setdefault(script["ending"][key], None)
    except (OSError, KeyError, ValueError):
        pass
    order.update({k: None for k in eds if k not in order})
    return {"texts": [{"id": k, "scene": order[k], "value": eds[k]["value"], "kind": eds[k].get("kind", "short-text"),
                       "max_chars": eds[k]["max_chars"], "max_lines": eds[k].get("max_lines")} for k in order]}
