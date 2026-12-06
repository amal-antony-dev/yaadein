"""Plays the hand-written gift start to finish in a headless browser, like a recipient: waits for each scene's
camera move, taps or holds each prop at its real screen position, continues, and reads the ending letter.
Screenshots of every scene go to var/screens/. Needs the player's npm packages (skipped otherwise)."""

import json
import socket
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
PLAYER = ROOT / "player"
GIFT = ROOT / "library" / "gifts" / "chennai-mail"
SCREENS = ROOT / "var" / "screens"
PORT = 5175

pytestmark = pytest.mark.skipif(not (PLAYER / "node_modules").exists(), reason="player npm packages not installed")


def _wait_port(port: int, timeout: float = 30) -> None:
    end = time.time() + timeout
    while time.time() < end:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise TimeoutError(f"nothing listening on {port}")


@pytest.fixture(scope="module")
def player_url():
    subprocess.run(["npm", "run", "build"], cwd=PLAYER, check=True, capture_output=True)
    server = subprocess.Popen(["npx", "vite", "preview", "--host", "127.0.0.1", "--port", str(PORT), "--strictPort"], cwd=PLAYER,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _wait_port(PORT)
        yield f"http://127.0.0.1:{PORT}"
    finally:
        server.terminate()
        server.wait(10)


@pytest.mark.parametrize("viewport", [{"width": 1280, "height": 800}, {"width": 390, "height": 844}],
                         ids=["laptop", "phone"])
def test_the_gift_plays_start_to_finish(player_url, viewport):
    from playwright.sync_api import sync_playwright

    script = json.loads((GIFT / "scene.json").read_text())
    manifest = json.loads((GIFT / "manifest.json").read_text())["editables"]
    SCREENS.mkdir(parents=True, exist_ok=True)
    label = "laptop" if viewport["width"] > 800 else "phone"
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport=viewport)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        outside = []   # a gift never loads anything from another host (fonts, models, decoders, music: all ours)
        page.on("request", lambda r: outside.append(r.url) if not r.url.startswith((player_url, "data:", "blob:")) else None)
        page.goto(f"{player_url}/?quality=low")
        page.wait_for_function("window.__yaadein && window.__yaadein.ready", timeout=20000)

        for scene in script["scenes"]:
            page.wait_for_function(f"window.__yaadein.scene === {json.dumps(scene['id'])}", timeout=20000)
            seen = page.evaluate("window.__yaadein.events.length")
            interactions = []
            for cue in scene["timeline"]:
                if cue["at"].startswith(("tap:", "hold:")) and cue["at"] not in interactions:
                    interactions.append(cue["at"])
            if any(c["do"] == "camera" for c in scene["timeline"]):   # tap only once the camera has settled
                page.wait_for_function(f"window.__yaadein.events.slice({seen}).includes('camera_done')", timeout=30000)
            for trigger in interactions:
                kind, prop = trigger.split(":")
                hint = page.wait_for_selector(f'[data-testid="hint-{prop}"]', timeout=15000)
                box = hint.bounding_box()   # press the label itself, as a person would
                page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                page.mouse.down()
                time.sleep(0.9 if kind == "hold" else 0.05)
                page.mouse.up()
                page.wait_for_function(f"window.__yaadein.events.slice({seen}).includes({json.dumps(trigger)})", timeout=5000)
            page.wait_for_selector("[data-testid=continue]", timeout=30000)
            for cue in scene["timeline"]:   # every text the scene shows is on screen, with the manifest's words
                if cue["do"] == "show":
                    assert manifest[cue["text"]]["value"] in page.inner_text(f'[data-testid="text-{cue["text"]}"]')
            time.sleep(1.2)   # let text and button fade-ins finish before the screenshot
            page.screenshot(path=str(SCREENS / f"{label}-{scene['id']}.png"))
            page.click("[data-testid=continue]")

        page.wait_for_selector("[data-testid=ending]", timeout=15000)
        assert manifest[script["ending"]["then"]]["value"] in page.inner_text("[data-testid=ending]")
        assert not page.query_selector(".screen-texts .text"), "scene texts must be cleared at the ending"
        time.sleep(1.5)
        page.screenshot(path=str(SCREENS / f"{label}-ending.png"))
        page.click(".credits-toggle")
        credits = page.inner_text("[data-testid=credits]")
        assert "Poly Pizza" in credits and "Gymnopédie" in credits and "Caveat" in credits, credits
        assert "Lora" in credits, credits                                   # the bundled theme font (serif_soft)
        # the theme font really loaded from the gift, not a device fallback
        assert page.evaluate("document.fonts.check('16px \"Yaadein Lora\"') && [...document.fonts]"
                             ".some(f => f.family.includes('Yaadein Lora') && f.status === 'loaded')")
        browser.close()
    assert not outside, f"requests to other hosts: {outside}"
    assert not [e for e in errors if "WebGL" not in e and "GPU stall" not in e], errors


def test_a_slightly_missed_tap_still_counts(player_url):
    """The touch area is bigger than the prop: a click 25px off its centre still taps it."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.goto(f"{player_url}/?quality=low")
        page.wait_for_selector('[data-testid="hint-snack"]', timeout=20000)
        page.wait_for_function("window.__yaadein.events.includes('camera_done')", timeout=20000)
        pos = page.evaluate("window.__yaadein.propScreen('snack')")
        page.mouse.click(pos["x"] + 25, pos["y"] + 10)
        page.wait_for_function("window.__yaadein.events.includes('tap:snack')", timeout=5000)
        browser.close()


def test_a_transition_covers_the_change_and_uncovers_the_new_scene(player_url):
    """M5 slice 4: the loading screen goes once the first scene is ready; Continue covers the old scene, the scene
    changes while covered, the cover lifts once the new scene is ready, and Continue is hidden meanwhile."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.goto(f"{player_url}/?quality=low")
        page.wait_for_function("window.__yaadein.events.includes('camera_done')", timeout=20000)
        assert not page.query_selector("[data-testid=loading]")
        pos = page.evaluate("window.__yaadein.propScreen('snack')")
        page.mouse.click(pos["x"], pos["y"])
        page.click("[data-testid=continue]", timeout=30000)
        page.wait_for_selector("[data-testid=transition].veil-in", timeout=2000)
        assert page.evaluate("window.__yaadein.scene") == "train"           # still the old scene while covering
        assert not page.query_selector("[data-testid=continue]")
        page.wait_for_function("window.__yaadein.scene === 'hospital'", timeout=3000)
        page.wait_for_selector("[data-testid=transition]", state="detached", timeout=10000)
        browser.close()


def test_watch_again_starts_from_the_first_scene(player_url):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.goto(f"{player_url}/?quality=low&scene=varkala")
        page.click("[data-testid=continue]", timeout=40000)
        page.click("[data-testid=again]", timeout=15000)
        page.wait_for_function("window.__yaadein.scene === 'train'", timeout=5000)
        page.wait_for_selector('[data-testid="hint-snack"]', timeout=20000)
        browser.close()
