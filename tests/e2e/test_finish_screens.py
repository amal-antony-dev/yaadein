"""The sender's finishing screens in a real browser against a running API (no models: the safety check is off for
this test server): a built gift opens on its preview, a text is changed, the lock is set, the gift is approved and
the edit link is shown once. Screenshots of each screen go to var/screens/finish/. FICTIONAL data (the hand-built
gift). Needs the player's npm packages."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import TEST_DSN, _ensure_database
from test_player_playthrough import GIFT, PLAYER, _wait_port

ROOT = Path(__file__).parents[2]
PORT = 8766
BASE = f"http://127.0.0.1:{PORT}"
SCREENS = ROOT / "var" / "screens" / "finish"

pytestmark = pytest.mark.skipif(not (PLAYER / "node_modules").exists(), reason="player npm packages not installed")


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    storage = tmp_path_factory.mktemp("storage")
    asyncio.run(_ensure_database())
    env = {**os.environ, "DATABASE_URL": TEST_DSN, "STORAGE_DIR": str(storage), "SAFETY_CHECK": "false"}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "yaadein.api.main:app", "--port", str(PORT)], cwd=ROOT,
                              env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _wait_port(PORT)
        yield storage
    finally:
        server.terminate()
        server.wait(10)


def _ready_build(gift_id: str, storage: Path) -> None:
    """The gift's build, ready: its package holds the hand-built gift and a real player build."""
    from yaadein.builder import orchestrator as O
    from yaadein.builder.package import _store_player, prefix
    from yaadein.builder.state import BuildState, TextsState
    from yaadein.concepts.schemas import Concept
    from yaadein.core.config import settings
    from yaadein.core.db import pool as db
    from yaadein.core.db.repo import Q
    from yaadein.deployer.publish import build_player

    settings().storage_dir = storage
    concept = Concept.model_validate(json.loads((ROOT / "evals" / "concepts" / "rohan-kavu.json").read_text())["concepts"][0])

    async def run():
        await db.open_pool(TEST_DSN)
        try:
            async with db.acquire() as conn:
                c = await conn.fetchrow(Q.insert_concept, gift_id, 1, 0, 1, None, "journey", concept.model_dump(), {},
                                        None, "accepted")
                await conn.execute(Q.set_gift_stage, gift_id, "building")
                row = await O.start(conn, gift_id, c["id"])
            pre = prefix(row["id"])
            folder = storage / pre
            folder.mkdir(parents=True)
            for f in ("scene.json", "manifest.json"):
                shutil.copy(GIFT / f, folder / f)
            dist, _ = build_player()
            _store_player(pre, dist)
            texts = TextsState(manifest=json.loads((folder / "manifest.json").read_text()))
            state = BuildState.model_validate(row["state"]).model_copy(update={"package": pre, "step": "preview", "texts": texts})
            await db.execute("UPDATE builds SET status = 'ready', step = 'preview', state = $2 WHERE id = $1", row["id"],
                             state.model_dump(mode="json"))
        finally:
            await db.close_pool()
    asyncio.run(run())


def test_a_sender_finishes_and_publishes_their_gift(api):
    from playwright.sync_api import sync_playwright
    SCREENS.mkdir(parents=True, exist_ok=True)
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.on("pageerror", lambda e: errors.append(str(e)))
        gift_id = page.request.post(f"{BASE}/gifts").json()["gift_id"]      # the sender's cookie, in this browser
        with ThreadPoolExecutor(1) as pool:                                 # playwright's own loop runs here
            pool.submit(_ready_build, gift_id, api).result()

        page.goto(f"{BASE}/gifts/{gift_id}/finish")
        page.wait_for_selector("#preview:not([hidden])", timeout=15000)
        frame = page.frame_locator("#previewFrame")
        frame.locator("canvas").wait_for(timeout=20000)                     # the gift really plays in the preview
        page.wait_for_function("document.querySelector('#previewFrame').contentWindow.__yaadein?.scene === 'train'",
                               timeout=20000)
        page.wait_for_timeout(2500)
        page.screenshot(path=str(SCREENS / "1-preview.png"))

        page.click("#preview [data-go=texts]")
        field = page.locator('[data-id="train.line1"]')
        field.wait_for(timeout=10000)
        field.fill("Chennai Mail. Seat 42, and you.")
        page.screenshot(path=str(SCREENS / "2-texts.png"), full_page=True)
        page.click("#saveTexts")
        page.wait_for_selector("#preview:not([hidden])", timeout=10000)
        texts = page.request.get(f"{BASE}/gifts/{gift_id}/texts").json()["texts"]
        assert texts[0] == {**texts[0], "id": "train.line1", "scene": 1, "value": "Chennai Mail. Seat 42, and you."}
        assert [t["id"] for t in texts][-2:] == ["letter", "signoff"]       # in the order the recipient sees them

        page.click("#preview [data-go=lock]")
        page.fill("#question", "Where did we first meet?")
        page.fill("#answers input", "Chennai Mail")
        page.click("#addAnswer")
        page.locator("#answers input").nth(1).fill("on the train")
        page.screenshot(path=str(SCREENS / "3-lock.png"), full_page=True)
        page.click("#approve")
        page.wait_for_selector("#editLinkBox:not([hidden])", timeout=10000)
        assert "/edit/" in page.inner_text("#editLink") and "/g/" in page.inner_text("#giftLink")
        assert "Publishing" in page.text_content("#doneEyebrow")             # no deploy worker runs in this test
        page.screenshot(path=str(SCREENS / "4-done.png"), full_page=True)

        page.reload()                                                       # the edit link is never shown again
        page.wait_for_selector("#done:not([hidden])", timeout=10000)
        assert page.is_hidden("#editLinkBox") and page.is_visible("#lostEdit")
        browser.close()
    assert not [e for e in errors if "WebGL" not in e], errors
