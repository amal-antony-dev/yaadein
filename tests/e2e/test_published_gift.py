"""The whole published path, for real: publish the hand-built gift (real player build, live smoke test against a
running API), open the link in a headless browser like a recipient (lock screen, a wrong answer, the right one, the
first scene plays), then change a text through the edit link and see it in the gift. Needs the player's npm
packages and the test database."""

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import TEST_DSN, _ensure_database
from test_player_playthrough import PLAYER, _wait_port

ROOT = Path(__file__).parents[2]
GIFT = ROOT / "library" / "gifts" / "chennai-mail"
PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"

pytestmark = pytest.mark.skipif(not (PLAYER / "node_modules").exists(), reason="player npm packages not installed")


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    storage = tmp_path_factory.mktemp("storage")
    asyncio.run(_ensure_database())
    # no real model from a test server: the edit's safety check called Groq here (with .env's key) and a slow reply
    # outran the test's wait, so this test failed now and then; the check itself is unit-tested (fake model)
    env = {**os.environ, "DATABASE_URL": TEST_DSN, "STORAGE_DIR": str(storage), "SAFETY_CHECK": "false",
           "PHOTO_SUGGESTIONS": "false"}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "yaadein.api.main:app", "--port", str(PORT)], cwd=ROOT,
                              env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _wait_port(PORT)
        yield storage
    finally:
        server.terminate()
        server.wait(10)


def _publish(storage: Path):
    from yaadein.core.config import settings
    from yaadein.core.db import pool as db
    from yaadein.deployer import publish as pub

    settings().storage_dir = storage   # the same store the running API reads

    async def run():
        await db.open_pool(TEST_DSN)
        try:
            return await pub.publish(GIFT, title="A gift for you",
                                     lock=pub.Lock("question", ["Chennai Mail"], "Where did we first meet?"), base_url=BASE)
        finally:
            await db.close_pool()
    return asyncio.run(run())   # includes the live smoke test


def test_a_recipient_opens_the_published_gift_and_the_sender_edits_it(api):
    from playwright.sync_api import sync_playwright

    p = _publish(api)
    assert p.link == f"{BASE}/g/{p.code}/"
    import urllib.error
    import urllib.request
    with pytest.raises(urllib.error.HTTPError, match="404"):   # the capability probe isn't part of a gift
        urllib.request.urlopen(f"{p.link}probe.html")
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(p.link + "?quality=low")
        page.wait_for_selector("[data-testid=lock]", timeout=20000)
        assert "Where did we first meet?" in page.inner_text("[data-testid=lock]")

        page.fill("[data-testid=answer]", "Bangalore")
        page.click("[data-testid=open]")
        page.wait_for_selector("[data-testid=lock-error]", timeout=10000)
        assert "not it" in page.inner_text("[data-testid=lock-error]")

        page.fill("[data-testid=answer]", "the chennai mail")   # "the" is not in the answer: must still fail
        page.click("[data-testid=open]")
        page.wait_for_function("document.querySelector('[data-testid=lock-error]')", timeout=10000)
        page.fill("[data-testid=answer]", "chennai mail")
        page.click("[data-testid=open]")
        page.wait_for_function("window.__yaadein.scene === 'train'", timeout=20000)
        page.wait_for_function("window.__yaadein.events.includes('camera_done')", timeout=30000)
        page.wait_for_selector('[data-testid="text-train.line1"]', timeout=10000)

        # the sender changes the first line through the edit link
        editor = browser.new_page()
        editor.goto(p.edit_link)
        editor.wait_for_selector("textarea#train\\.line1", timeout=10000)
        editor.fill("textarea#train\\.line1", "Chennai Mail, 2019. Seat 42, and you.")
        editor.click("#save")
        editor.wait_for_selector(".msg:not(.error)", timeout=10000)
        assert "Saved" in editor.inner_text(".msg")

        # the recipient reloads: still unlocked in this tab, and the new words are there
        page.reload()
        page.wait_for_function("window.__yaadein && window.__yaadein.events.includes('camera_done')", timeout=30000)
        assert "Seat 42, and you." in page.inner_text('[data-testid="text-train.line1"]')
        browser.close()
    assert not [e for e in errors if "WebGL" not in e], errors


def test_a_queued_publish_smoke_tests_without_knowing_the_answer(api):
    """The deploy worker's path: the link was reserved when the sender approved (answers stored hashed only), so
    the live smoke test checks the content with a server-signed token instead of the answer."""
    from yaadein.core.config import settings
    from yaadein.core.db import pool as db
    from yaadein.deployer import publish as pub

    settings().storage_dir = api

    async def run():
        await db.open_pool(TEST_DSN)
        try:
            async with db.acquire() as conn:
                code, _ = await pub.register(conn, title="A gift for you",
                                             lock=pub.Lock("question", ["Chennai Mail"], "Where did we first meet?"))
            await pub.go_live(code, GIFT, base_url=BASE, lock=None)
            return code, await db.fetchval("SELECT status FROM published_gifts WHERE code = $1", code)
        finally:
            await db.close_pool()
    code, status = asyncio.run(run())
    assert status == "live"


def test_a_published_gift_shows_its_photos_only_after_the_lock(api, tmp_path):
    """M5: the photos ship in media/, can't be fetched before the lock opens (no signed link), and load in the
    recipient's browser once it does."""
    import urllib.error
    import urllib.request
    from playwright.sync_api import sync_playwright
    import photo_gift
    from yaadein.core.config import settings
    from yaadein.core.db import pool as db
    from yaadein.deployer import publish as pub

    gift = photo_gift.write(tmp_path / "gift")
    settings().storage_dir = api

    async def run():
        await db.open_pool(TEST_DSN)
        try:
            return await pub.publish(gift, title="A gift for you",
                                     lock=pub.Lock("question", ["Chennai Mail"], "Where did we first meet?"), base_url=BASE)
        finally:
            await db.close_pool()
    p = asyncio.run(run())
    for url in (f"{BASE}/api/g/{p.code}/media/p1.jpg", f"{p.link}media/p1.jpg", f"{p.link}gift/media/p1.jpg"):
        with pytest.raises(urllib.error.HTTPError):          # locked: no way to the photo without a signed link
            urllib.request.urlopen(url)
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(p.link + "?quality=low")
        page.wait_for_selector("[data-testid=lock]", timeout=20000)
        page.fill("[data-testid=answer]", "chennai mail")
        page.click("[data-testid=open]")
        page.wait_for_function("window.__yaadein.scene === 'train'", timeout=20000)
        page.wait_for_function("window.__yaadein.photos.loaded.length >= 1", timeout=30000)
        assert page.evaluate("window.__yaadein.photos.failed") == []
        assert all(u.startswith("blob:") for u in page.evaluate("window.__yaadein.photos.loaded"))   # fetched once
        browser.close()
    assert not [e for e in errors if "WebGL" not in e], errors
