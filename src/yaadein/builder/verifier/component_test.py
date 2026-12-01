"""Renders ONE new component in the test studio (kit:env/studio) and reports what's wrong, for the Author.

The test gift is one scene: the studio, the component on the plinth (a prop) or played at it (an effect), a camera
move to the plinth's framed view. In a headless browser (like verifier/playthrough.py, served straight from the
player build), it:
- waits for the camera to settle; a prop must be drawn and fit the frame chosen for its footprint;
- screenshots it ("before"), then taps it (a prop) or plays the effect, waits, and screenshots again ("after");
- an animation or effect must visibly change the picture near the component;
- any error in the browser, or a request to another host, fails it.
"""

import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from yaadein.builder.state import Issue
from yaadein.builder.verifier.playthrough import IGNORED_CONSOLE, LAUNCH_ARGS, ORIGIN, _serve

VIEWPORT = {"width": 960, "height": 720}
MIN_CHANGE = 1.5            # mean pixel change (0-255) near the component for an animation/effect to count as visible
STUDIO = "kit:env/studio@1"
THEME = {"palette": ["#1d2b44", "#e07a5f", "#f2cc8f", "#f4f1de"], "lighting": "warm", "font": "serif_soft"}


@dataclass
class ComponentReport:
    findings: list[Issue] = field(default_factory=list)
    before: Path | None = None
    after: Path | None = None
    view: dict | None = None


def frame_for(footprint: list[float] | None) -> str:
    size = max(footprint or [0.3])
    return "small" if size <= 0.45 else "medium" if size <= 1.1 else "large"


def test_gift(ref: str, kind: str, name: str, params: dict, animations: list[str], footprint: list[float] | None,
              style: str) -> tuple[dict, dict]:
    """The one-scene test gift: (scene.json, manifest.json) as plain dicts."""
    cues = [{"at": "start", "do": "camera", "use": "kit:cam/dolly@1", "from": "studio_start", "to": "plinth", "seconds": 1.5}]
    scene = {"id": "test", "title": "", "signature": True, "environment": {"use": STUDIO, "params": {"frame": frame_for(footprint)}}}
    if kind == "prop":
        scene["props"] = [{"id": name, "use": ref, "at": "plinth.top", "params": params}]
        cues += [{"at": "camera_done", "do": "hint", "target": name, "label": "tap"},
                 *[{"at": f"tap:{name}", "do": "play", "target": name, "animation": a} for a in animations[:1]],
                 {"at": f"tap:{name}", "do": "allow_continue"}]
    else:
        cues += [{"at": "camera_done", "do": "effect", "use": ref, "target": "plinth", "params": params, "seconds": 3},
                 {"at": "effect_done", "do": "allow_continue"}]
    scene["timeline"] = cues
    script = {"format": 1, "player": "0.1.0", "target": "both", "theme": {**THEME, "style": style},
              "flow": "tap_to_continue", "scenes": [scene]}
    return script, {"editables": {}}


def _change(a: Path, b: Path, centre: tuple[float, float] | None) -> float:
    one, two = Image.open(a).convert("L"), Image.open(b).convert("L")
    if centre:
        x, y = centre
        box = (max(0, int(x) - 220), max(0, int(y) - 220), min(one.width, int(x) + 220), min(one.height, int(y) + 220))
        if box[2] > box[0] and box[3] > box[1]:
            one, two = one.crop(box), two.crop(box)
    return ImageStat.Stat(ImageChops.difference(one, two)).mean[0]


async def render(gift: Path, dist: Path, out: Path, kind: str, name: str, animated: bool) -> ComponentReport:
    from playwright.async_api import async_playwright

    out.mkdir(parents=True, exist_ok=True)
    report = ComponentReport()
    add = report.findings.append
    errors: list[str] = []
    outside: list[str] = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(args=LAUNCH_ARGS)
        try:
            page = await browser.new_page(viewport=VIEWPORT)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            await page.route("**/*", lambda r: _serve(r, gift, dist, outside))

            async def wait(js: str, seconds: float) -> bool:
                try:
                    await page.wait_for_function(js, timeout=seconds * 1000)
                    return True
                except Exception:   # noqa: BLE001 (a timeout is the finding)
                    return False

            await page.goto(f"{ORIGIN}/index.html?quality=low")
            if not await wait("window.__yaadein && window.__yaadein.scene === 'test'", 30):
                add(Issue(path=name, rule="no_start", message="the test scene never started"))
                return report
            if not await wait("window.__yaadein.events.includes('camera_done')", 20):
                add(Issue(path=name, rule="no_start", message="the test scene's camera never settled (the page broke?)"))
                return report
            await asyncio.sleep(0.8)
            centre = None
            if kind == "prop":
                view = await page.evaluate("(id) => window.__yaadein.propView && window.__yaadein.propView(id)", name)
                report.view = view
                if view is None:
                    add(Issue(path=name, rule="not_drawn", message="nothing is drawn: the component renders no visible mesh"))
                else:
                    centre = (view["x"], view["y"])
                    if view["onScreen"] < 6:
                        add(Issue(path=name, rule="bigger_than_footprint", message=(
                            f"it is much bigger than its footprint (only {view['onScreen']}/9 of it fits the view "
                            f"framed for that footprint): make it smaller or declare its real footprint")))
                    elif view["height"] < 0.04:
                        add(Issue(path=name, rule="too_small", message=(
                            f"it is tiny for its footprint ({view['height']:.0%} of the screen's height): make it "
                            f"larger, or declare a smaller footprint")))
            else:
                centre = (VIEWPORT["width"] / 2, VIEWPORT["height"] / 2)
            report.before = out / "before.png"
            await _shot(page, report.before)

            if kind == "prop":
                try:
                    hint = await page.wait_for_selector(f'[data-testid="hint-{name}"]', timeout=8000)
                    box = await hint.bounding_box()
                    await page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                except Exception:   # noqa: BLE001
                    add(Issue(path=name, rule="not_tappable", message="its tap hint never appeared or couldn't be tapped"))
                await asyncio.sleep(2.0)
            else:
                await asyncio.sleep(1.8)          # mid-effect: the effect runs for 3 seconds
            report.after = out / "after.png"
            await _shot(page, report.after)
            if animated or kind == "fx":
                change = _change(report.before, report.after, centre)
                if change < MIN_CHANGE:
                    what = "its animation" if kind == "prop" else "the effect"
                    add(Issue(path=name, rule="no_visible_change", message=(
                        f"{what} doesn't visibly change anything (mean change {change:.1f} near it): make the "
                        f"motion or light clearly visible")))
        finally:
            await browser.close()
    for url in list(dict.fromkeys(outside))[:2]:
        add(Issue(path=name, rule="outside_request", message=f"it asks another host for {url}: nothing may be loaded"))
    for e in list(dict.fromkeys(e for e in errors if not any(s in e for s in IGNORED_CONSOLE)))[:3]:
        add(Issue(path=name, rule="runtime_error", message=f"error in the browser: {e[:300]}"))
    return report


HIDE_UI = ".hint, .continue, .mute, .credits-toggle { visibility: hidden !important; }"


async def _shot(page, path: Path) -> None:
    """A screenshot of the 3D view only: the player's buttons hidden (the judge looks at the component)."""
    style = await page.add_style_tag(content=HIDE_UI)
    await page.screenshot(path=str(path))
    await style.evaluate("el => el.remove()")


def write_gift(folder: Path, script: dict, manifest: dict) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scene.json").write_text(json.dumps(script))
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return folder
