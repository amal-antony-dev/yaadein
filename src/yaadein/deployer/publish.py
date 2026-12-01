"""The publisher (DESIGN.md §4.5): a deterministic job, run only after the sender approves the gift.

    validate the scene description and the texts against the kit
    build the player once and freeze it into the gift (a later player change can't break a published gift)
    store the files privately: player/, scene.json, manifest.json, media/; and the public part: public.json, preview.png
    register the gift: link code, edit-key hash, lock (hashed answers), reveal time
    smoke-test the LIVE link: the page loads, a wrong answer is refused, the right one unlocks, the content matches
    pass -> the gift link + the private edit link · fail -> roll back (files and record): never a broken link

    uv run python -m yaadein.deployer.publish library/gifts/chennai-mail --title "A gift for you" \
        --question "Where did we first meet?" --answer "Chennai Mail" --answer "on the train" \
        [--reveal 2026-12-24T00:00:00+05:30] [--base-url http://127.0.0.1:8000 | --no-smoke]

M0 publishes hand-built gifts from a folder; from M3 the build worker calls publish() with its output.
"""

import argparse
import asyncio
import hashlib
import io
import json
import logging
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import UUID

from PIL import Image, ImageDraw, ImageFont

from yaadein.builder.validate import validate
from yaadein.core import kit, storage
from yaadein.core import published as P
from yaadein.core.config import ROOT
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q
from yaadein.core.schemas.scene import Manifest, Script

log = logging.getLogger(__name__)
PLAYER = ROOT / "player"


class PublishFailed(Exception):
    pass


@dataclass
class Lock:
    kind: str                       # question | password
    answers: list[str]              # accepted answers (a password has one)
    question: str | None = None
    hint: str | None = None

    def check(self) -> None:
        if self.kind not in ("question", "password"):
            raise PublishFailed(f"unknown lock kind {self.kind!r}")
        if self.kind == "question" and not (self.question or "").strip():
            raise PublishFailed("a question lock needs the question")
        if not [a for a in self.answers if P.normalise(a, self.kind)]:
            raise PublishFailed("the lock needs at least one answer")
        if self.kind == "password" and len(self.answers) != 1:
            raise PublishFailed("a password lock has exactly one password")
        if self.kind == "password" and len(self.answers[0].strip()) < 6:
            raise PublishFailed("a password needs at least 6 characters")


@dataclass
class Published:
    code: str
    link: str
    edit_link: str
    player_version: str


# ---- steps --------------------------------------------------------------------------------------------------------

def check_gift(source: Path) -> tuple[Script, Manifest]:
    """Validates a gift folder; its own components (components/, from a build) count as part of the kit."""
    script = Script.model_validate_json((source / "scene.json").read_text())
    manifest = Manifest.model_validate_json((source / "manifest.json").read_text())
    token = kit.use_gift_components(source / "components")
    try:
        issues = validate(script, manifest, kit.catalogue())
    finally:
        kit.reset_gift_components(token)
    if issues:
        raise PublishFailed("the gift doesn't validate:\n  " + "\n  ".join(map(str, issues)))
    return script, manifest


def build_player() -> tuple[Path, str]:
    """Builds the player and returns the build folder and its version (package version + content hash)."""
    r = subprocess.run(["npm", "run", "build"], cwd=PLAYER, capture_output=True, text=True)
    if r.returncode:
        raise PublishFailed(f"player build failed:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    return PLAYER / "dist", version_of(PLAYER / "dist")


def version_of(dist: Path) -> str:
    """package version + a hash of the build's files (source maps aside)."""
    h = hashlib.sha256()
    for f in sorted(p for p in dist.rglob("*") if p.is_file() and p.suffix != ".map"):
        h.update(str(f.relative_to(dist)).encode())
        h.update(f.read_bytes())
    version = json.loads((PLAYER / "package.json").read_text())["version"]
    return f"{version}+{h.hexdigest()[:10]}"


def preview_image(title: str, palette: list[str]) -> bytes:
    """The link preview for chat apps: the gift's colours and its public title. Nothing else about the gift."""
    w, h = 1200, 630
    top, bottom = _rgb(palette[0]), _rgb(palette[1] if len(palette) > 1 else palette[0])
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        t = (y / h) ** 1.6
        row = tuple(round(a + (b - a) * t * 0.55) for a, b in zip(top, bottom))
        for x in range(w):
            px[x, y] = row
    d = ImageDraw.Draw(img)
    light = _rgb(palette[-1])
    font, small = ImageFont.load_default(size=64), ImageFont.load_default(size=30)
    lines = _wrap(d, title, font, w - 200)
    y = h / 2 - len(lines) * 40
    for line in lines:
        d.text((w / 2, y), line, font=font, fill=light, anchor="mm")
        y += 80
    d.text((w / 2, h - 70), "a gift is waiting for you", font=small, fill=light, anchor="mm")
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    s = hex_colour.lstrip("#")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def _wrap(d: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if d.textlength(trial, font=font) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    return [*lines, line][:3]


def store_files(code: str, source: Path, dist: Path, script: Script, manifest: Manifest, public: dict) -> None:
    pre = P.prefix(code)
    storage.put_tree(f"{pre}/player", dist)
    player = storage.local_path(f"{pre}/player")
    for p in {*player.rglob("*.map"), *player.glob("probe.html"), *player.glob("assets/probe-*")}:
        p.unlink(missing_ok=True)   # source maps and the capability probe stay with us
    storage.put(f"{pre}/scene.json", P.dumps(script.model_dump(mode="json", exclude_none=True)).encode())
    storage.put(f"{pre}/manifest.json", P.dumps(manifest.model_dump(mode="json")).encode())
    storage.put(f"{pre}/public.json", P.dumps(public).encode())
    storage.put(f"{pre}/preview.png", preview_image(public["title"], script.theme.palette))
    media = source / "media"
    if media.is_dir():
        for f in media.iterdir():
            if not P.SAFE_MEDIA.match(f.name):
                raise PublishFailed(f"media file name not allowed: {f.name}")
            storage.put(f"{pre}/media/{f.name}", f.read_bytes())


def smoke_test(base_url: str, code: str, lock: Lock | None, manifest: Manifest) -> None:
    """Opens the LIVE link like a recipient would. Raises PublishFailed on anything wrong.
    lock=None (a queued publish: the answers are only stored hashed): unlocking with the right answer can't be
    tried, so the content is checked with a token signed by the server key instead."""
    def req(method: str, path: str, body: dict | None = None, headers: dict | None = None) -> tuple[int, bytes]:
        r = urllib.request.Request(base_url.rstrip("/") + path, method=method,
                                   data=json.dumps(body).encode() if body is not None else None,
                                   headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(r, timeout=15) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except OSError as e:
            raise PublishFailed(f"smoke test: {base_url} isn't reachable ({e})") from None

    status, page = req("GET", f"/g/{code}/")
    if status != 200 or b"__YAADEIN_GIFT__" not in page:
        raise PublishFailed(f"smoke test: the gift page returned {status}")
    asset = page.decode().split('src="./', 1)[-1].split('"', 1)[0]
    if req("GET", f"/g/{code}/{asset}")[0] != 200:
        raise PublishFailed("smoke test: the player's code doesn't load")
    if req("GET", f"/api/g/{code}/content")[0] != 401:
        raise PublishFailed("smoke test: the content is reachable without unlocking")
    if req("POST", f"/api/g/{code}/unlock", {"answer": "definitely not the answer"})[0] not in (401, 403):
        raise PublishFailed("smoke test: a wrong answer wasn't refused")
    if lock is not None:
        status, body = req("POST", f"/api/g/{code}/unlock", {"answer": lock.answers[0]})
        if status == 403:
            return   # not revealed yet: the lock can't be opened until then, which is correct
        if status != 200:
            raise PublishFailed(f"smoke test: the right answer didn't unlock ({status})")
        token = json.loads(body)["token"]
    else:
        token, _ = P.new_token(code)
    status, body = req("GET", f"/api/g/{code}/content", headers={"Authorization": f"Bearer {token}"})
    if status == 403 and lock is None:
        return   # not revealed yet
    sent = json.loads(body)["manifest"]["editables"] if status == 200 else {}
    if {k: e["value"] for k, e in sent.items()} != {k: e.value for k, e in manifest.editables.items()}:
        raise PublishFailed("smoke test: the unlocked content doesn't match the gift")


# ---- the job ------------------------------------------------------------------------------------------------------

def _check_request(title: str, lock: Lock, reveal_at: datetime | None) -> None:
    lock.check()
    if not title.strip() or len(title) > 80:
        raise PublishFailed("the title must be 1-80 characters")
    if reveal_at is not None and reveal_at.tzinfo is None:
        raise PublishFailed("the reveal time needs a time zone (e.g. 2026-12-24T00:00:00+05:30)")


async def register(conn, *, title: str, lock: Lock, reveal_at: datetime | None = None,
                   gift_id: UUID | None = None) -> tuple[str, str]:
    """Reserves the link: a 'publishing' record with the lock's answers hashed and the edit key's hash. Returns
    (code, edit key): the key exists only in this return value (the sender gets it once, never stored)."""
    _check_request(title, lock, reveal_at)
    code = P.new_code()
    edit_key, edit_key_hash = P.new_edit_key()
    answers = [P.hash_answer(a, lock.kind) for a in lock.answers if P.normalise(a, lock.kind)]
    await conn.execute(Q.insert_published, code, gift_id, title.strip(), "", edit_key_hash, lock.kind,
                       lock.question, lock.hint, answers, reveal_at)
    return code, edit_key


async def go_live(code: str, source: Path, *, base_url: str | None, lock: Lock | None = None) -> str:
    """Stores a registered gift's files, marks it live and smoke-tests the live link. On any failure its files are
    removed and the record is left as it was ('publishing'), so it can be tried again. Returns the player version."""
    g = await db.fetchrow(Q.load_published, code)
    if g is None:
        raise PublishFailed(f"{code} isn't registered")
    if g["status"] == "live":
        return g["player_version"]          # a retried job after success: nothing to do
    script, manifest = check_gift(source)
    if (source / "player" / "index.html").exists():   # a built gift: ship the player it was verified with
        dist = source / "player"
        version = await asyncio.to_thread(version_of, dist)
    else:                                              # a hand-built gift folder (M0): build the kit's player
        dist, version = await asyncio.to_thread(build_player)
    public = P.public_json(g["title"], g["lock_kind"], g["lock_question"], g["lock_hint"], g["reveal_at"])
    try:
        await asyncio.to_thread(store_files, code, source, dist, script, manifest, public)
        await db.execute(Q.set_published_player, code, version)
        await db.execute(Q.mark_published_live, code)
        if base_url:
            await asyncio.to_thread(smoke_test, base_url, code, lock, manifest)
    except BaseException:
        log.exception("publishing %s failed; rolling back its files", code)
        storage.delete_prefix(P.prefix(code))
        await db.execute(Q.mark_published_publishing, code)
        raise
    return version


def links(code: str, edit_key: str, base_url: str | None) -> tuple[str, str]:
    base = (base_url or "").rstrip("/")
    return f"{base}/g/{code}/", f"{base}/edit/{code}#key={edit_key}"


async def publish(source: Path, *, title: str, lock: Lock, reveal_at: datetime | None = None, gift_id: UUID | None = None,
                  base_url: str | None = "http://127.0.0.1:8000") -> Published:
    """Publishes a gift folder (scene.json, manifest.json, optional media/) in one go (the CLI, hand-built gifts).
    base_url=None skips the smoke test. A failure removes the record too: never a broken link."""
    _check_request(title, lock, reveal_at)
    check_gift(source)
    async with db.acquire() as conn:
        code, edit_key = await register(conn, title=title, lock=lock, reveal_at=reveal_at, gift_id=gift_id)
    try:
        version = await go_live(code, source, base_url=base_url, lock=lock)
    except BaseException:
        await db.execute(Q.delete_published_record, code)
        raise
    link, edit_link = links(code, edit_key, base_url)
    return Published(code=code, link=link, edit_link=edit_link, player_version=version)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="publish", description="Publish a gift folder as a private link.")
    ap.add_argument("source", type=Path)
    ap.add_argument("--title", default="A gift for you")
    lock = ap.add_mutually_exclusive_group(required=True)
    lock.add_argument("--question")
    lock.add_argument("--password")
    ap.add_argument("--answer", action="append", default=[], help="an accepted answer (repeat for alternatives)")
    ap.add_argument("--hint")
    ap.add_argument("--reveal", type=datetime.fromisoformat, help="ISO time with zone, e.g. 2026-12-24T00:00:00+05:30")
    ap.add_argument("--base-url", default="http://127.0.0.1:8000", help="where the API runs, for the smoke test")
    ap.add_argument("--no-smoke", action="store_true", help="skip the live smoke test")
    a = ap.parse_args(argv)
    lk = (Lock("question", a.answer, a.question, a.hint) if a.question else Lock("password", [a.password], None, a.hint))

    async def run() -> Published:
        await db.open_pool()
        try:
            return await publish(a.source, title=a.title, lock=lk, reveal_at=a.reveal,
                                 base_url=None if a.no_smoke else a.base_url)
        finally:
            await db.close_pool()

    try:
        p = asyncio.run(run())
    except PublishFailed as e:
        sys.exit(f"not published: {e}")
    print(f"published {p.code} (player {p.player_version})\n  gift link: {p.link}\n  edit link: {p.edit_link}  (private)")


if __name__ == "__main__":
    main()
