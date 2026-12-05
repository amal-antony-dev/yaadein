"""The published gift: what a recipient opens, and the sender's edit link (DESIGN.md §5).

    GET    /g/{code}/                     the gift page: the frozen player + public.json only (title, lock, reveal time)
    GET    /g/{code}/{file}               the player's files and the link preview image (no personal content)
    POST   /api/g/{code}/unlock           checks the answer (rate-limited) and the reveal time -> short-lived token
    GET    /api/g/{code}/content          with the token: scene description, manifest, signed media URLs
    GET    /api/g/{code}/media/{name}     a media file, by signed URL (minutes)
    GET    /edit/{code}#key=…             the sender's edit page (the key stays in the fragment: never sent in a URL)
    GET    /api/g/{code}/editables        the texts and their limits            (X-Edit-Key)
    PATCH  /api/g/{code}/editables        validated text edits, live at once    (X-Edit-Key)
    DELETE /api/g/{code}                  the sender deletes the gift and its files (X-Edit-Key)

Personal content (texts, scene description, media) is only ever returned after the lock is passed, or to the sender.
"""

import asyncio
import hashlib
import hmac
import html
import json
import logging
import mimetypes
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from yaadein.core import safety, published as P
from yaadein.core import storage
from yaadein.core.config import settings
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q
from yaadein.core.schemas.scene import Manifest

log = logging.getLogger(__name__)
router = APIRouter()
STATIC = Path(__file__).parents[1] / "static"

UNLOCK_WINDOW_S = 15 * 60
MAX_FAILS_PER_CLIENT = 5      # per visitor per window
MAX_FAILS_PER_GIFT = 60       # everyone together per window (guessing spread over many addresses)
PRIVATE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"}


class UnlockIn(BaseModel):
    answer: str = Field(max_length=200)


class EditsIn(BaseModel):
    edits: dict[str, str]


# ---- helpers ------------------------------------------------------------------------------------------------------

async def _gift(code: str, *, live: bool = True):
    g = await db.fetchrow(Q.load_published, code) if P.valid_code(code) else None
    if g is None or (live and g["status"] != "live"):
        if g is not None and g["status"] == "deleted":
            raise HTTPException(410, "This gift is no longer available.")
        raise HTTPException(404, "This gift link doesn't exist.")
    return g


def _not_yet(g) -> bool:
    return g["reveal_at"] is not None and datetime.now(timezone.utc) < g["reveal_at"]


def _client(request: Request) -> str:
    addr = request.client.host if request.client else "?"
    if settings().trust_proxy and (fwd := request.headers.get("x-forwarded-for")):
        addr = fwd.split(",")[0].strip()
    # keyed hash: the stored value can't be turned back into an address
    return hmac.new(P._secret(), addr.encode(), hashlib.sha256).hexdigest()[:32]


def _manifest(code: str) -> Manifest:
    return Manifest.model_validate_json(storage.get(f"{P.prefix(code)}/manifest.json"))


async def _sender(code: str, key: str | None):
    g = await _gift(code)
    if not P.check_edit_key(key, g["edit_key_hash"]):
        raise HTTPException(404, "This gift link doesn't exist.")   # don't reveal that it exists
    return g


def _editables_out(g, m: Manifest) -> dict:
    return {"code": g["code"], "title": g["title"], "link": f"/g/{g['code']}/",
            "lock": {"kind": g["lock_kind"], "question": g["lock_question"]},
            "reveal_at": g["reveal_at"].isoformat() if g["reveal_at"] else None,
            "editables": {k: e.model_dump(exclude={"source"}) for k, e in m.editables.items()}}


# ---- the gift page ------------------------------------------------------------------------------------------------

@router.get("/g/{code}", include_in_schema=False)
async def gift_page_redirect(code: str):
    return RedirectResponse(f"/g/{code}/", status_code=308)


@router.get("/g/{code}/", include_in_schema=False)
async def gift_page(code: str, request: Request):
    try:
        g = await _gift(code)
    except HTTPException as e:
        return HTMLResponse(_message_page(e.detail), status_code=e.status_code, headers=PRIVATE)
    public = json.loads(storage.get(f"{P.prefix(code)}/public.json"))
    page = storage.get(f"{P.prefix(code)}/player/index.html").decode()
    base = str(request.base_url).rstrip("/")
    title = html.escape(g["title"])
    config = json.dumps({"code": code, "api": f"/api/g/{code}", **public}).replace("<", "\\u003c")
    head = (f'<meta name="robots" content="noindex, nofollow">'
            f'<meta property="og:title" content="{title}">'
            f'<meta property="og:description" content="A gift is waiting for you.">'
            f'<meta property="og:image" content="{base}/g/{code}/preview.png">'
            f'<meta name="twitter:card" content="summary_large_image">'
            f'<script>window.__YAADEIN_GIFT__ = {config};</script>')
    page = _set_title(page, title).replace("</head>", head + "</head>", 1)
    return HTMLResponse(page, headers=PRIVATE)


def _set_title(page: str, title: str) -> str:
    start, end = page.find("<title>"), page.find("</title>")
    return page[:start] + f"<title>{title}</title>" + page[end + len("</title>"):] if start >= 0 and end > start else page


def _message_page(text: str) -> str:
    return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta name="robots" content="noindex"><title>Yaadein</title>'
            f'<body style="font:18px/1.5 Georgia,serif;display:grid;place-items:center;min-height:90vh;color:#333">'
            f'<p>{html.escape(text)}</p>')


@router.get("/g/{code}/{path:path}", include_in_schema=False)
async def gift_file(code: str, path: str):
    await _gift(code)
    key = f"{P.prefix(code)}/preview.png" if path == "preview.png" else f"{P.prefix(code)}/player/{path}"
    if path in ("", "index.html") or ".." in path or not storage.exists(key):
        raise HTTPException(404)
    # the player's built files have content hashes in their names: cache them for good
    cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "public, max-age=300"
    return FileResponse(storage.local_path(key), media_type=mimetypes.guess_type(path)[0],
                        headers={"Cache-Control": cache, "X-Content-Type-Options": "nosniff"})


# ---- unlocking and content ----------------------------------------------------------------------------------------

@router.post("/api/g/{code}/unlock")
async def unlock(code: str, body: UnlockIn, request: Request):
    g = await _gift(code)
    if _not_yet(g):
        return JSONResponse({"detail": "This gift isn't ready to open yet.", "reveal_at": g["reveal_at"].isoformat()},
                            status_code=403, headers=PRIVATE)
    client = _client(request)
    fails = await db.fetchrow(Q.recent_unlock_failures, code, client, UNLOCK_WINDOW_S)
    if fails["by_client"] >= MAX_FAILS_PER_CLIENT or fails["by_all"] >= MAX_FAILS_PER_GIFT:
        return JSONResponse({"detail": "Too many tries. Please wait a few minutes and try again."}, status_code=429,
                            headers={**PRIVATE, "Retry-After": str(UNLOCK_WINDOW_S)})
    ok = await asyncio.to_thread(P.check_answer, body.answer, g["lock_kind"], g["lock_answers"])
    await db.execute(Q.record_unlock_attempt, code, client, ok)
    if not ok:
        left = MAX_FAILS_PER_CLIENT - fails["by_client"] - 1
        return JSONResponse({"detail": "That's not it. Try again." if left else "That's not it.", "tries_left": left},
                            status_code=401, headers=PRIVATE)
    token, exp = P.new_token(code)
    return JSONResponse({"token": token, "expires_at": exp}, headers=PRIVATE)


@router.get("/api/g/{code}/content")
async def content(code: str, authorization: str | None = Header(default=None)):
    g = await _gift(code)
    token = authorization.removeprefix("Bearer ").strip() if authorization else None
    if not P.check_token(code, token):
        raise HTTPException(401, "Please unlock the gift first.")
    if _not_yet(g):
        raise HTTPException(403, "This gift isn't ready to open yet.")
    pre = P.prefix(code)
    media_dir = storage.local_path(f"{pre}/media")
    media = {p.name: P.media_url(code, p.name) for p in sorted(media_dir.iterdir())} if media_dir.is_dir() else {}
    m = _manifest(code)
    return JSONResponse({"scene": json.loads(storage.get(f"{pre}/scene.json")),
                         "manifest": {"editables": {k: e.model_dump(exclude={"source"}) for k, e in m.editables.items()},
                                      "photos": {k: p.model_dump() for k, p in m.photos.items()}},
                         "media": media}, headers=PRIVATE)


@router.get("/api/g/{code}/media/{name}")
async def media(code: str, name: str, exp: str = "", sig: str = ""):
    await _gift(code)
    key = f"{P.prefix(code)}/media/{name}"
    if not P.SAFE_MEDIA.match(name) or not P.check_media(code, name, exp, sig) or not storage.exists(key):
        raise HTTPException(404)
    return FileResponse(storage.local_path(key), headers={"Cache-Control": "private, max-age=600",
                                                          "X-Content-Type-Options": "nosniff"})


# ---- the sender's edit link ---------------------------------------------------------------------------------------

@router.get("/edit/{code}", include_in_schema=False)
async def edit_page(code: str):
    return FileResponse(STATIC / "edit.html", headers=PRIVATE | {"X-Robots-Tag": "noindex"})


@router.get("/api/g/{code}/editables")
async def editables(code: str, x_edit_key: str | None = Header(default=None)):
    g = await _sender(code, x_edit_key)
    return JSONResponse(_editables_out(g, _manifest(code)), headers=PRIVATE)


@router.patch("/api/g/{code}/editables")
async def edit_texts(code: str, body: EditsIn, x_edit_key: str | None = Header(default=None)):
    await _sender(code, x_edit_key)
    try:                                                      # the limits first (cheap), then the safety check,
        before = _manifest(code)                              # outside the lock: it calls a model
        checked = P.apply_edits(before, body.edits)
    except P.EditRejected as e:
        raise HTTPException(422, str(e)) from None
    changed = {k: checked.editables[k].value for k in body.edits if checked.editables[k].value != before.editables[k].value}
    problems = await safety.check(changed)
    if problems:
        raise HTTPException(422, " ".join(problems))
    async with db.acquire() as conn, conn.transaction():
        g = await conn.fetchrow(Q.lock_published, code)       # one edit at a time per gift
        if g is None or g["status"] != "live":
            raise HTTPException(404, "This gift link doesn't exist.")
        try:
            updated = P.apply_edits(_manifest(code), body.edits)
        except P.EditRejected as e:
            raise HTTPException(422, str(e)) from None
        storage.put(f"{P.prefix(code)}/manifest.json", P.dumps(updated.model_dump(mode="json")).encode())
        await conn.execute(Q.touch_published, code)
    log.info("gift %s: %d text(s) edited", code, len(body.edits))
    return JSONResponse(_editables_out(g, updated), headers=PRIVATE)


@router.delete("/api/g/{code}", status_code=204)
async def delete_gift(code: str, x_edit_key: str | None = Header(default=None)):
    await _sender(code, x_edit_key)
    async with db.acquire() as conn, conn.transaction():
        await conn.fetchrow(Q.lock_published, code)
        storage.delete_prefix(P.prefix(code))
        await conn.execute(Q.tombstone_published, code)
    log.info("gift %s deleted by its sender", code)
    return Response(status_code=204, headers=PRIVATE)
