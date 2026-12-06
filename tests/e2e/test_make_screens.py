"""The sender's making screens in a real browser, end to end, with scripted fake models (no model is ever called):
the API and the concept worker run in this process (one event loop in a background thread), so the interviewer and
the concept generator can be faked. A sender starts at /make, fills the basics, answers the interview in the chat,
skips photos, picks the device and vibe, sees three idea cards, chooses one, tweaks it, and makes it: the page moves
on to the finishing screens. Screenshots go to var/screens/make/. FICTIONAL data only."""

import asyncio
import json
import threading
import time
from pathlib import Path

import pytest

from conftest import TEST_DSN, _ensure_database
from test_player_playthrough import PLAYER, _wait_port
from yaadein.builder.verifier.component_test import sample_photo

ROOT = Path(__file__).parents[2]
PORT = 8767
BASE = f"http://127.0.0.1:{PORT}"
SCREENS = ROOT / "var" / "screens" / "make"
PHOTO = ROOT / "var" / "test_photos" / "train-window-rain.jpg"   # public domain, no people (var/test_photos/SOURCES.md)

pytestmark = pytest.mark.skipif(not (PLAYER / "node_modules").exists(), reason="player npm packages not installed")


@pytest.fixture
def server(monkeypatch, tmp_path):
    import uvicorn
    import test_concepts as TC
    import test_intake_api as TI
    from yaadein.api.main import app
    from yaadein.concepts import generator, worker as concept_worker
    from yaadein.core import bus
    from yaadein.core.config import settings
    from yaadein.intake import interviewer

    asyncio.run(_ensure_database())
    monkeypatch.setattr(settings(), "database_url", TEST_DSN)
    monkeypatch.setattr(settings(), "storage_dir", tmp_path / "storage")
    monkeypatch.setattr(interviewer, "next_turn", TI.fake_turn)
    monkeypatch.setattr(generator, "generate_one", TC.fake_generate_one)
    monkeypatch.setattr(generator, "refine", TC.fake_refine)

    async def code_plan(brief, target, vibe, slots):
        return generator.fallback_plan(brief, slots)
    monkeypatch.setattr(generator, "make_plan", code_plan)
    monkeypatch.setattr(bus, "RETRY_BACKOFF", (0, 0, 0))

    async def fake_vision(model, system, messages, schema, **kw):   # the photo reader: links the first told memory
        import re
        from yaadein.core.llm import LLMResult
        first = re.search(r"^(\d+): ", messages[0]["content"], re.M)
        return LLMResult(raw=json.dumps({"description": "Rain on a train window, green fields outside",
                                         "caption": "Rain on the window", "memory": int(first[1]) if first else None}),
                         seconds=0.1, tokens=50)
    from yaadein.core import llm
    monkeypatch.setattr(llm, "complete_json", fake_vision)

    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    stop = threading.Event()

    async def run():
        serving = asyncio.create_task(srv.serve())
        while not srv.started:
            await asyncio.sleep(0.05)
        work = asyncio.create_task(concept_worker.worker().run())     # ideas come from the job queue
        while not stop.is_set():
            await asyncio.sleep(0.1)
        work.cancel()
        srv.should_exit = True
        await serving

    thread = threading.Thread(target=lambda: asyncio.run(run()), daemon=True)
    thread.start()
    _wait_port(PORT)
    yield
    stop.set()
    thread.join(15)


def _visible(page) -> str:
    return page.evaluate("[...document.querySelectorAll('.view')].find(v => !v.hidden)?.id || ''")


def test_a_sender_makes_a_gift_from_basics_to_an_accepted_idea(server):
    from playwright.sync_api import sync_playwright
    SCREENS.mkdir(parents=True, exist_ok=True)
    errors, shots = [], set()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.on("pageerror", lambda e: errors.append(str(e)))

        def shot(name):
            if name not in shots:
                shots.add(name)
                page.screenshot(path=str(SCREENS / f"{len(shots)}-{name}.png"), full_page=True)

        page.goto(f"{BASE}/make")
        shot("start")
        page.click("#start")
        page.wait_for_url("**/make", timeout=10000)
        page.wait_for_selector("#basics:not([hidden])", timeout=10000)
        page.fill("#senderName", "Rohan")
        page.fill("#recipientName", "Kavya")
        page.fill("#nickname", "Kavu")
        page.click("#relationship >> text=Partner")
        page.click("#occasion >> text=Birthday")
        shot("basics")
        page.click("#basicsGo")

        deadline = time.time() + 90
        while time.time() < deadline and "/finish" not in page.url:
            view = _visible(page)
            if view == "interview":
                if page.is_visible("#replyOptions button") and page.locator("#replyOptions button").count() == 2 \
                        and page.is_hidden("#composer"):
                    shot("checkpoint")
                    page.locator("#replyOptions button").nth(1).click()          # "show me ideas"
                elif page.is_visible("#composer"):
                    shot("interview")
                    seen = page.locator(".msg.bot").count()
                    page.fill("#answer", "detail: I love her courage")
                    page.click("#send")
                    page.wait_for_function(f"document.querySelectorAll('.msg.bot').length > {seen} || "
                                           "[...document.querySelectorAll('.view')].find(v => !v.hidden)?.id !== 'interview'",
                                           timeout=15000)
                else:
                    page.wait_for_timeout(200)
            elif view == "photos":
                if not page.locator("#photoList .photo").count():     # one photo, its suggestion used with two taps
                    page.set_input_files("#photoInput", str(PHOTO) if PHOTO.exists() else {
                        "name": "p.jpg", "mimeType": "image/jpeg", "buffer": sample_photo((800, 600))})
                    page.wait_for_selector(".chips.suggest button", timeout=15000)
                    shot("photos-suggested")
                    page.locator(".chips.suggest button", has_text="Use").click()
                    assert page.input_value("#photoList input") == "Rain on the window"
                    page.locator(".chips.suggest button", has_text="Is it").click()
                    assert page.eval_on_selector("#photoList select", "s => s.value") not in ("", "other")
                    page.wait_for_function("document.querySelectorAll('.chips.suggest button').length === 0")
                shot("photos")
                page.click("#photosDone")
                page.wait_for_function("document.querySelector('#photos').hidden", timeout=10000)
            elif view == "choose":
                title = page.inner_text("#chooseTitle")
                shot("choose-" + ("device" if "open" in page.text_content("#chooseEyebrow") else "vibe"))
                page.locator("#chooseOptions .option").first.click()
                page.wait_for_function(f"document.querySelector('#chooseTitle').textContent !== {title!r} || "
                                       "document.querySelector('#choose').hidden", timeout=10000)
            elif view == "ideas":
                page.wait_for_function("document.querySelectorAll('#cards .idea:not(.pending)').length === 3",
                                       timeout=20000)
                shot("ideas")
                page.locator("#cards .idea:not(.pending) >> text=Choose this one").first.click()
                page.wait_for_selector("#refine:not([hidden])", timeout=10000)
            elif view == "refine":
                if page.locator("#versions button").count() < 2:
                    page.fill("#tweakText", "make it calmer")
                    page.click("#tweakForm .send")
                    page.wait_for_function("document.querySelectorAll('#versions button').length === 2", timeout=20000)
                    assert "calmer" in page.inner_text("#chosenCard")
                    shot("refine")
                else:
                    page.click("#accept")
                    page.wait_for_url("**/finish", timeout=15000)
            else:
                page.wait_for_timeout(200)

        assert "/finish" in page.url, f"stuck on {_visible(page)}"
        assert "photos-suggested" in shots                                          # the photo step was really used
        page.wait_for_selector("#building:not([hidden])", timeout=10000)        # the build was queued
        shot("finish-building")
        page.goto(f"{BASE}/make")                                                   # the welcome page offers to resume
        assert page.is_visible("#resume")
        browser.close()
    assert not errors, errors
