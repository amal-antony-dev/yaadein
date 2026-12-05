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
STUDIO = "kit:env/studio@1"
LIGHTS = ("bright", "dark")
PLAY_AT, HINT_AT = 3, 7       # seconds from the scene's start (the camera settles at 1.5)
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


PROBE = "kit:prop/snack_packet@1"   # a small known prop (0.15 x 0.1 m) placed on an environment's surfaces
MAX_SURFACES = 3


def test_gift(ref: str, kind: str, name: str, params: dict, animations: list[str], footprint: list[float] | None,
              style: str, anchors: dict | None = None) -> tuple[dict, dict]:
    """The test gift: (scene.json, manifest.json) as plain dicts."""
    if kind == "env":
        return _env_gift(ref, params, anchors or {}, style)
    cues = [{"at": "start", "do": "camera", "use": "kit:cam/dolly@1", "from": "studio_start", "to": "plinth", "seconds": 1.5}]
    scene = {"id": "test", "title": "", "signature": True, "environment": {"use": STUDIO, "params": {"frame": frame_for(footprint)}}}
    photos = _photo_params(ref)
    if kind == "prop":
        params = {**{n: SAMPLE_ID for n in photos}, **params}   # a photo component shows the sample photo
        # the animation plays on a timer BEFORE the hint appears, so the before/after shots differ only by the
        # animation (a hint highlights the prop, and tapping removes the highlight: that must not count as motion);
        # then the hint, and a tap, to check the prop can be touched
        scene["props"] = [{"id": name, "use": ref, "at": "plinth.top", "params": params}]
        cues += [*[{"at": f"start+{PLAY_AT}s", "do": "play", "target": name, "animation": a} for a in animations[:1]],
                 {"at": f"start+{HINT_AT}s", "do": "hint", "target": name, "label": "tap"},
                 {"at": f"tap:{name}", "do": "allow_continue"}]
    else:
        # an effect: first the dark studio WITHOUT it (the baseline), then the same view with it, both scene-wide
        # (as in a scene's effects) and played by a cue at the plinth, so either kind of effect shows
        # in a bright and a dark room: a lit effect (petals) is meant for lit scenes, a glow for dark ones
        scenes = []
        for light in LIGHTS:
            env = {"use": STUDIO, "params": {"frame": "medium", "light": light}}
            scenes += [{"id": f"base_{light}", "title": "", "signature": False, "environment": env,
                        "timeline": [cues[0], {"at": "camera_done", "do": "allow_continue"}]},
                       {"id": f"fx_{light}", "title": "", "signature": light == LIGHTS[-1], "environment": env,
                        "effects": [{"use": ref, "params": params}],
                        "timeline": [cues[0], {"at": "camera_done", "do": "effect", "use": ref, "target": "plinth",
                                               "params": params, "seconds": 3},
                                     {"at": "effect_done", "do": "allow_continue"}]}]
        script = {"format": 1, "player": "0.1.0", "target": "both", "theme": {**THEME, "style": style},
                  "flow": "tap_to_continue", "scenes": scenes}
        return script, {"editables": {}}
    scene["timeline"] = cues
    script = {"format": 1, "player": "0.1.0", "target": "both", "theme": {**THEME, "style": style},
              "flow": "tap_to_continue", "scenes": [scene]}
    if photos and kind == "prop":
        return script, {"editables": {"photos.p1": {"value": SAMPLE_CAPTION, "max_chars": 60, "source": "caption"}},
                        "photos": {SAMPLE_ID: {"file": f"media/{SAMPLE_ID}.jpg", "width": SAMPLE_SIZE[0],
                                               "height": SAMPLE_SIZE[1], "caption": "photos.p1"}}}
    return script, {"editables": {}}


SAMPLE_ID, SAMPLE_SIZE, SAMPLE_CAPTION = "p1", (640, 480), "The pier at sunset"


def _photo_params(ref: str) -> list[str]:
    from yaadein.core import kit
    from yaadein.core.schemas.scene import photo_params
    c = kit.catalogue().get(ref)
    return photo_params(c) if c else []


def sample_photo(size: tuple[int, int] = SAMPLE_SIZE) -> bytes:
    """A made-up landscape photo (drawn in code, no people): a sky gradient, a sun, hills and water. Photo
    components are tested and judged with it."""
    import io
    from PIL import ImageDraw
    w, h = size
    img = Image.new("RGB", size)
    d = ImageDraw.Draw(img)
    for y in range(h):                       # dusk sky into warm horizon
        t = y / h
        d.line([(0, y), (w, y)], fill=(int(40 + 200 * t), int(60 + 90 * t), int(120 - 30 * t)))
    d.ellipse([w * 0.58, h * 0.38, w * 0.74, h * 0.59], fill=(255, 214, 140))
    d.polygon([(0, h * 0.62), (w * 0.3, h * 0.45), (w * 0.55, h * 0.6), (w * 0.8, h * 0.5), (w, h * 0.62), (w, h), (0, h)],
              fill=(52, 70, 60))
    d.rectangle([0, h * 0.72, w, h], fill=(48, 88, 120))
    for i in range(12):                      # light on the water
        x = w * 0.66 + (i % 3 - 1) * 14
        d.line([(x - 18 + i * 2, h * 0.75 + i * 7), (x + 18 - i * 2, h * 0.75 + i * 7)], fill=(250, 200, 140), width=2)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=88)
    return out.getvalue()


def _env_gift(ref: str, params: dict, anchors: dict, style: str) -> tuple[dict, dict]:
    """One scene per surface (up to MAX_SURFACES): the place itself, a small known prop on that surface, and a camera
    move to it. The first second shows the place from its first viewpoint (the overview for the judge)."""
    kind_of = {n: (a.kind if hasattr(a, "kind") else a["kind"]) for n, a in anchors.items()}
    views = [n for n, k in kind_of.items() if k == "viewpoint" and not n.endswith(".view")]
    surfaces = [n for n, k in kind_of.items() if k == "surface"][:MAX_SURFACES]
    scenes = []
    for i, surface in enumerate(surfaces):
        # aim as a script would: at the spot whose framed view (<spot>.view) the place provides, if any
        spot = surface.rsplit(".", 1)[0] if "." in surface else surface
        to = surface if f"{surface}.view" in kind_of else spot if f"{spot}.view" in kind_of else surface
        cam = {"at": "start+1.5s", "do": "camera", "use": "kit:cam/dolly@1", "to": to, "seconds": 1.5}
        if views:
            cam["from"] = views[0]
        scenes.append({"id": f"spot{i}", "title": "", "signature": i == len(surfaces) - 1,
                       "environment": {"use": ref, "params": params},
                       "props": [{"id": "probe", "use": PROBE, "at": surface, "params": {}}],
                       "timeline": [cam, {"at": "camera_done", "do": "allow_continue"}]})
    script = {"format": 1, "player": "0.1.0", "target": "both", "theme": {**THEME, "style": style},
              "flow": "tap_to_continue", "scenes": scenes}
    return script, {"editables": {}}


MIN_PROP_CHANGE = 0.001   # share of the box around a prop that must change when it animates. Calibrated on the
                          # hand-built kit with the animation played before the hint (no highlight in the shots):
                          # snack packet flap 0.4%, tumblers' clink 2.7%, lamp brightening 77%; no motion: exactly 0.
                          # Whether a small motion is clear enough: the judge.
MIN_COVERAGE = 0.0001     # an effect must change at least this share of the frame (~70 px). Calibrated on the kit at
                          # high quality: dust motes 0.02%, petals 0.03%, fireflies 0.3%, a glow 9%; a broken effect
                          # changes exactly 0 (the baseline is otherwise identical). Subtle vs too faint: the judge.
WASHOUT = 60              # ... and not brighten the whole frame by more than this (0-255): a white wash


def _effect_change(before: Path, after: Path) -> tuple[float, float]:
    """(share of the frame that visibly changed, how much brighter the whole frame got)."""
    one, two = Image.open(before).convert("L"), Image.open(after).convert("L")
    diff = ImageChops.difference(one, two).point(lambda v: 255 if v > 12 else 0)
    coverage = ImageStat.Stat(diff).mean[0] / 255
    return coverage, ImageStat.Stat(two).mean[0] - ImageStat.Stat(one).mean[0]


def _prop_change(before: Path, after: Path, view: dict) -> float:
    """Share of the pixels in a box around the prop (sized to it on screen) that visibly changed."""
    one, two = Image.open(before).convert("L"), Image.open(after).convert("L")
    half = max(80, view["height"] * one.height * 0.75)
    x, y = view["x"], view["y"]
    box = (int(max(0, x - half)), int(max(0, y - half * 1.2)), int(min(one.width, x + half)), int(min(one.height, y + half)))
    if box[2] <= box[0] or box[3] <= box[1]:
        return 0.0
    diff = ImageChops.difference(one.crop(box), two.crop(box)).point(lambda v: 255 if v > 12 else 0)
    return ImageStat.Stat(diff).mean[0] / 255


async def render(gift: Path, dist: Path, out: Path, kind: str, name: str, animated: bool,
                 surfaces: list[str] | None = None) -> ComponentReport:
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

            # effects at their intended look (the player thins particles for phones at run time); props as phones see them
            await page.goto(f"{ORIGIN}/index.html?quality={'high' if kind == 'fx' else 'low'}")
            if kind == "fx":
                await _effect(page, wait, report, out, name)
            elif kind == "env":
                await _environment(page, wait, report, out, name, surfaces)
            else:
                await _prop(page, wait, report, out, name, animated)
        finally:
            await browser.close()
    _browser_findings(report, name, errors, outside)
    return report


async def _prop(page, wait, report: ComponentReport, out: Path, name: str, animated: bool) -> None:
    """A prop on the plinth: drawn, the right size for its footprint, and its animation visible when tapped."""
    add = report.findings.append
    if not await wait("window.__yaadein && window.__yaadein.scene === 'test'", 30):
        add(Issue(path=name, rule="no_start", message="the test scene never started"))
        return
    if not await wait("window.__yaadein.events.includes('camera_done')", 20):
        add(Issue(path=name, rule="no_start", message="the test scene's camera never settled (the page broke?)"))
        return
    await asyncio.sleep(0.5)                  # before the animation starts (at PLAY_AT)
    view = await page.evaluate("(id) => window.__yaadein.propView && window.__yaadein.propView(id)", name)
    report.view = view
    centre = None
    if view is None:
        add(Issue(path=name, rule="not_drawn", message="nothing is drawn: the component renders no visible mesh"))
    else:
        centre = (view["x"], view["y"])
        if view["onScreen"] < 6:
            add(Issue(path=name, rule="bigger_than_footprint", message=(
                f"it is much bigger than its footprint (only {view['onScreen']}/9 of it fits the view framed for "
                f"that footprint): make it smaller or declare its real footprint")))
        elif view["height"] < 0.04:
            add(Issue(path=name, rule="too_small", message=(
                f"it is tiny for its footprint ({view['height']:.0%} of the screen's height): make it larger, or "
                f"declare a smaller footprint")))
    report.before = out / "before.png"
    await _shot(page, report.before)
    await asyncio.sleep(PLAY_AT - 1.5 - 0.5 + 2.2)   # the animation has played for ~2 s; the hint isn't up yet
    report.after = out / "after.png"
    await _shot(page, report.after)
    try:
        hint = await page.wait_for_selector(f'[data-testid="hint-{name}"]', timeout=10000)
        box = await hint.bounding_box()
        seen = await page.evaluate("window.__yaadein.events.length")
        await page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        if not await wait(f"window.__yaadein.events.slice({seen}).includes('tap:{name}')", 5):
            raise TimeoutError
    except Exception:   # noqa: BLE001
        add(Issue(path=name, rule="not_tappable", message="its tap hint never appeared, or tapping it did nothing"))
    if animated and view is not None:
        change = _prop_change(report.before, report.after, view)
        if change < MIN_PROP_CHANGE:
            add(Issue(path=name, rule="no_visible_change", message=(
                f"its animation doesn't visibly change anything ({change:.1%} of the area around it changes): "
                f"make the motion or light clearly visible")))


def _browser_findings(report: ComponentReport, name: str, errors: list[str], outside: list[str]) -> None:
    add = report.findings.append
    for url in list(dict.fromkeys(outside))[:2]:
        add(Issue(path=name, rule="outside_request", message=f"it asks another host for {url}: nothing may be loaded"))
    for e in list(dict.fromkeys(e for e in errors if not any(s in e for s in IGNORED_CONSOLE)))[:3]:
        add(Issue(path=name, rule="runtime_error", message=f"error in the browser: {e[:300]}"))


async def _environment(page, wait, report: ComponentReport, out: Path, name: str, surfaces: list[str] | None) -> None:
    """Each surface in turn: the place loads (every anchor registered), the camera reaches the spot, and the small
    test prop placed there is drawn, on screen and not buried in the place's geometry."""
    add = report.findings.append
    for i, surface in enumerate(surfaces or []):
        seen = await page.evaluate("window.__yaadein ? window.__yaadein.events.length : 0")
        if not await wait(f"window.__yaadein && window.__yaadein.scene === 'spot{i}'", 30):
            add(Issue(path=name, rule="no_start", message="the place never loaded (it threw an error?)"))
            return
        if i == 0:
            await asyncio.sleep(0.9)              # the overview, before the camera moves (at 1.5 s)
            report.before = out / "before.png"
            await _shot(page, report.before)
        if not await wait(f"window.__yaadein.events.slice({seen}).includes('camera_done')", 20):
            add(Issue(path=name, rule="anchor_unregistered", message=(
                "the place never finished loading: an anchor it declares is never registered with <Anchor>, or "
                "the camera couldn't reach a spot")))
            return
        await asyncio.sleep(0.6)
        view = await page.evaluate("() => window.__yaadein.propView && window.__yaadein.propView('probe')")
        if i == 0:
            report.after = out / "after.png"
            await _shot(page, report.after)
            report.view = view
        if view is None or view["onScreen"] < 5 or view["seen"] < 5:
            what = "not drawn" if view is None else f"{view['seen']}/9 visible"
            add(Issue(path=name, rule="surface_unusable", message=(
                f"a small object placed on the surface '{surface}' isn't visible when the camera moves to it "
                f"({what}): the surface is buried in the place's geometry, floating, or facing away from the "
                f"cameras; put the anchor exactly on top of the thing it stands for")))
        try:
            await page.click("[data-testid=continue]", timeout=8000)
        except Exception:   # noqa: BLE001 (the last one leads to the ending)
            pass


async def _effect(page, wait, report: ComponentReport, out: Path, name: str) -> None:
    """In each room (bright, then dark): the baseline, then the same view with the effect. The effect must show
    clearly in at least one room, and wash the picture out in none."""
    add = report.findings.append
    seen_in: list[tuple[float, Path, Path, str, float]] = []
    for light in LIGHTS:
        before, after = out / f"before_{light}.png", out / f"after_{light}.png"
        for scene, shot in ((f"base_{light}", before), (f"fx_{light}", after)):
            seen = await page.evaluate("window.__yaadein ? window.__yaadein.events.length : 0")
            if not (await wait(f"window.__yaadein && window.__yaadein.scene === '{scene}'", 30)
                    and await wait(f"window.__yaadein.events.slice({seen}).includes('camera_done')", 20)):
                add(Issue(path=name, rule="no_start", message=f"the test scene '{scene}' never started (the effect "
                                                              f"broke it?)"))
                return
            await asyncio.sleep(1.5 if scene.startswith("fx_") else 0.8)   # mid-effect: a cue runs 3 seconds
            await _shot(page, shot)
            try:
                await page.click("[data-testid=continue]", timeout=8000)
            except Exception:   # noqa: BLE001 (the last scene's continue leads to the ending; fine either way)
                pass
        coverage, brighter = _effect_change(before, after)
        seen_in.append((coverage, before, after, light, brighter))
    washed = [f"{x[3]} (+{x[4]:.0f}/255)" for x in seen_in if x[4] > WASHOUT]
    if washed:
        add(Issue(path=name, rule="washes_out", message=(
            f"the effect washes the whole picture out in a {' and a '.join(washed)} room: keep it subtle: smaller, "
            f"more transparent, or fewer particles")))
    best = max(seen_in, key=lambda x: x[0])
    report.before, report.after = best[1], best[2]           # what the judge sees: where it shows most
    if best[0] < MIN_COVERAGE:
        add(Issue(path=name, rule="no_visible_change", message=(
            f"the effect is invisible in a bright and in a dark room (at most {best[0]:.1%} of the frame changes): "
            f"make it bright and large enough to see (particles of a few centimetres, spread through the view; a "
            f"glow of a metre or more)")))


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
    for photo in manifest.get("photos", {}).values():
        (folder / photo["file"]).parent.mkdir(exist_ok=True)
        (folder / photo["file"]).write_bytes(sample_photo((photo["width"], photo["height"])))
    return folder
