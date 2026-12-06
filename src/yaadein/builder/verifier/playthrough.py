"""Plays a gift folder (scene.json + manifest.json) in a headless browser like a recipient, and reports what's wrong.

No server: Playwright answers every request itself, from the player build (dist/) and the gift folder, so a gift
that asks another host for anything is caught. On each viewport (a 360 px phone, a laptop) it:
- waits for each scene's camera to settle, then measures how the prop to touch is framed (the player's propView
  hook: share of the prop on screen, share not hidden behind something, how tall it looks);
- presses each prop's hint label as a person would (holding for a hold) and checks the scene reacts;
- after each scene's interaction, every prop showing a sender's photo must be clearly seen, and every photo must load;
- waits for Continue, checks every text the scene shows is on screen, with the manifest's words, inside the
  screen and within its line limit; screenshots the scene; continues;
- reaches the ending and checks the letter and sign-off are there.

Every problem is an Issue whose path is the scene id ("scene2"), "ending" or "gift"; rules in BLOCKING stop a build,
the others are warnings worth fixing (framing, texts that don't fit).
"""

import asyncio
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlparse

from yaadein.builder.state import Issue

log = logging.getLogger(__name__)
HOST = "gift.verify"
ORIGIN = f"http://{HOST}"
VIEWPORTS = {"phone": {"width": 360, "height": 740}, "laptop": {"width": 1280, "height": 800}}
LAUNCH_ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
BLOCKING = {"no_start", "stuck", "camera_never_settles", "prop_missing", "no_hint", "hint_off_screen",
            "dead_interaction", "text_missing", "text_wrong", "no_ending", "console_error", "outside_request",
            "photo_not_seen", "photo_not_loaded", "style_not_applied"}
MIN_ON_SCREEN = 6 / 9         # of the prop's 9 sample points
MIN_SEEN = 5 / 9
MIN_HEIGHT = 0.06
MAX_BYTES = 5_000_000         # the whole gift, streamed (DESIGN.md §5: ~3-5 MB)
MAX_CLUTTER = 0.25            # share of the view blocked by something much nearer than the prop. Calibrated: the
                              # hand-built gift 0-0.09; the eval gift's train scene with a pillar in front 0.34-0.43             # share of the screen height
IGNORED_CONSOLE = ("WebGL", "GPU stall", "GL_CLOSE_PATH_NV")

TEXT_BOX = """(id) => {
  const el = document.querySelector(`[data-testid="text-${id}"]`);
  if (!el) return null;
  const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
  const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.3;
  return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: innerWidth, height: innerHeight,
           lines: Math.round(r.height / lh), text: el.innerText };
}"""


@dataclass
class PlayReport:
    findings: list[Issue] = field(default_factory=list)
    screenshots: list[Path] = field(default_factory=list)
    framing: dict[str, dict] = field(default_factory=dict)     # "phone/scene1/snack" -> propView numbers
    loaded: dict[str, int] = field(default_factory=dict)       # viewport -> bytes the gift loaded, start to end

    @property
    def blocking(self) -> list[Issue]:
        return [f for f in self.findings if f.rule in BLOCKING]


def _norm(s: str) -> str:
    return " ".join(s.split())


def framing_issues(scene_id: str, prop: str, view: dict | None, label: str) -> list[Issue]:
    if view is None:
        return [Issue(path=f"{scene_id}:{label}:{prop}", rule="prop_missing", message=f"'{prop}' isn't drawn in the scene")]
    n, out = view["points"], []
    if view["onScreen"] < MIN_ON_SCREEN * n:
        out.append(Issue(path=f"{scene_id}:{label}:{prop}", rule="out_of_frame", message=(
            f"when the camera settles, '{prop}' is mostly off screen "
            f"({view['onScreen']} of {n} points visible): end the camera move on it")))
    elif view["seen"] < MIN_SEEN * n:
        out.append(Issue(path=f"{scene_id}:{label}:{prop}", rule="hidden", message=(
            f"when the camera settles, '{prop}' is hidden behind something ({view['seen']} of {n} "
            f"points visible): move the camera so nothing stands between it and the prop")))
    if view.get("clutter", 0) > MAX_CLUTTER:
        out.append(Issue(path=f"{scene_id}:{label}:{prop}", rule="cramped", message=(
            f"when the camera settles, something much nearer than '{prop}' fills {view['clutter']:.0%} of the "
            f"view: move the camera past it, or come at '{prop}' from another side")))
    if view["height"] < MIN_HEIGHT:
        out.append(Issue(path=f"{scene_id}:{label}:{prop}", rule="too_small", message=(
            f"when the camera settles, '{prop}' fills only {view['height']:.0%} of the screen's height: "
            f"end the camera closer to it")))
    return out


def photo_props(scene: dict) -> list[str]:
    """The props of a scene that show one of the sender's photos (a "photo" / "photo_<n>" parameter)."""
    return [p["id"] for p in scene.get("props", [])
            if any(k == "photo" or k.startswith("photo_") for k in (p.get("params") or {}))]


def photo_issues(scene_id: str, prop: str, view: dict | None, label: str) -> list[Issue]:
    """A sender's photo must be clearly seen once the scene's interaction has played: in view, not hidden, not tiny."""
    path = f"{scene_id}:{label}:{prop}"
    if view is None:
        return [Issue(path=path, rule="photo_not_seen", message=f"the photo '{prop}' isn't drawn in the scene")]
    n = view["points"]
    if view["onScreen"] < MIN_ON_SCREEN * n or view["seen"] < MIN_SEEN * n or view["height"] < MIN_HEIGHT:
        return [Issue(path=path, rule="photo_not_seen", message=(
            f"after the interaction the sender's photo '{prop}' can't be seen clearly ({view['seen']} of {n} points "
            f"visible, {view['height']:.0%} of the screen's height): place it where the camera ends, on its own "
            f"spot or with an offset from what else stands there"))]
    return []


def text_issues(scene_id: str, text_id: str, box: dict | None, want: dict, label: str) -> list[Issue]:
    if box is None:
        return [Issue(path=f"{scene_id}:{label}:{text_id}", rule="text_missing", message=f"the text '{text_id}' never appears")]
    out = []
    if _norm(want["value"]) not in _norm(box["text"]):
        out.append(Issue(path=f"{scene_id}:{label}:{text_id}", rule="text_wrong", message=f"the text '{text_id}' shows other words"))
    if box["left"] < -2 or box["top"] < -2 or box["right"] > box["width"] + 2 or box["bottom"] > box["height"] + 2:
        out.append(Issue(path=f"{scene_id}:{label}:{text_id}", rule="text_off_screen", message=(
            f"the text '{text_id}' runs off the screen: place it on screen.top / screen.center / "
            f"screen.bottom, or on an anchor that is in view")))
    limit = want.get("max_lines")
    if limit and box["lines"] > limit:
        out.append(Issue(path=f"{scene_id}:{label}:{text_id}", rule="text_too_many_lines", message=(
            f"the text '{text_id}' takes {box['lines']} lines (at most {limit})")))
    return out


async def _serve(route, gift: Path, dist: Path, outside: list[str], sizes: dict[str, int] | None = None) -> None:
    url = urlparse(route.request.url)
    if url.hostname != HOST:
        outside.append(route.request.url)
        await route.abort()
        return
    path = unquote(url.path).lstrip("/") or "index.html"
    base, rel = (gift, path.removeprefix("gift/")) if path.startswith("gift/") else (dist, path)
    f = (base / rel).resolve()
    if not f.is_relative_to(base.resolve()) or not f.is_file():
        await route.fulfill(status=404, body="")
        return
    if sizes is not None:
        sizes[path] = f.stat().st_size
    await route.fulfill(path=str(f))


OUTLINED = {"toon", "watercolour", "paper_cut"}      # styles that draw a line round objects (player runtime/styles.ts)


def style_issues(style: str, seen: dict | None, label: str) -> list[Issue]:
    """The gift renders in its look: the player knew the style (an unknown one plays as low_poly), and a style with
    outlines drew some once the first scene had settled."""
    if not seen or seen.get("applied") != style:
        return [Issue(path=f"gift:{label}", rule="style_not_applied", message=(
            f"the gift should look '{style}' but plays as '{(seen or {}).get('applied')}'"))]
    if style in OUTLINED and not seen.get("outlines"):
        return [Issue(path=f"gift:{label}", rule="no_outlines", message=f"the '{style}' look draws no outlines")]
    return []


async def _play_one(browser, label: str, gift: Path, dist: Path, screens: Path, report: PlayReport) -> None:
    script = json.loads((gift / "scene.json").read_text())
    manifest = json.loads((gift / "manifest.json").read_text())["editables"]
    add = report.findings.append
    page = await browser.new_page(viewport=VIEWPORTS[label])
    errors: list[str] = []
    outside: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    sizes: dict[str, int] = {}
    await page.route("**/*", lambda r: _serve(r, gift, dist, outside, sizes))

    async def wait(js: str, timeout: float) -> bool:
        try:
            await page.wait_for_function(js, timeout=timeout * 1000)
            return True
        except Exception:   # noqa: BLE001 (a timeout is the finding)
            return False

    try:
        await page.goto(f"{ORIGIN}/index.html?quality=low")
        if not await wait("window.__yaadein && window.__yaadein.ready", 30):
            add(Issue(path=f"gift:{label}", rule="no_start", message=f"the gift never starts"))
            return
        for scene in script["scenes"]:
            sid = scene["id"]
            if not await wait(f"window.__yaadein.scene === {json.dumps(sid)}", 20):
                add(Issue(path=f"{sid}:{label}", rule="stuck", message=f"{sid} never starts"))
                return
            seen = await page.evaluate("window.__yaadein.events.length")
            cam = next((c for c in scene["timeline"] if c["do"] == "camera"), None)
            if cam and not await wait(f"window.__yaadein.events.slice({seen}).includes('camera_done')",
                                      cam.get("seconds", 5) + 20):
                add(Issue(path=f"{sid}:{label}", rule="camera_never_settles", message=f"the camera move never ends"))
                return
            triggers = list(dict.fromkeys(c["at"] for c in scene["timeline"] if c["at"].startswith(("tap:", "hold:"))))
            for trigger in triggers:
                kind, prop = trigger.split(":")
                view = await page.evaluate("(id) => window.__yaadein.propView && window.__yaadein.propView(id)", prop)
                report.framing[f"{label}/{sid}/{prop}"] = view
                report.findings.extend(framing_issues(sid, prop, view, label))
                try:
                    hint = await page.wait_for_selector(f'[data-testid="hint-{prop}"]', timeout=15000)
                except Exception:   # noqa: BLE001
                    add(Issue(path=f"{sid}:{label}", rule="no_hint", message=f"no hint appears on '{prop}' to {kind}"))
                    return
                box = await hint.bounding_box()
                vp = VIEWPORTS[label]
                if not box or not (0 <= box["x"] + box["width"] / 2 <= vp["width"] and
                                   0 <= box["y"] + box["height"] / 2 <= vp["height"]):
                    add(Issue(path=f"{sid}:{label}", rule="hint_off_screen", message=(
                        f"the '{kind}' hint on '{prop}' is off the screen, so it can't be touched: "
                        f"end the camera move on '{prop}'")))
                    return
                await page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                await page.mouse.down()
                await asyncio.sleep(0.9 if kind == "hold" else 0.05)
                await page.mouse.up()
                if not await wait(f"window.__yaadein.events.slice({seen}).includes({json.dumps(trigger)})", 5):
                    add(Issue(path=f"{sid}:{label}", rule="dead_interaction", message=f"a {kind} on '{prop}' does nothing"))
                    return
            try:
                await page.wait_for_selector("[data-testid=continue]", timeout=30000)
            except Exception:   # noqa: BLE001
                add(Issue(path=f"{sid}:{label}", rule="stuck", message=f"{sid} never lets the recipient continue"))
                return
            await asyncio.sleep(1.2)   # let texts fade in
            if photo_props(scene):
                await asyncio.sleep(1.5)   # photo reactions (a rise, a lift) take ~2.5 s
            for prop in photo_props(scene):
                view = await page.evaluate("(id) => window.__yaadein.propView && window.__yaadein.propView(id)", prop)
                report.framing[f"{label}/{sid}/{prop}"] = view
                report.findings.extend(photo_issues(sid, prop, view, label))
            for cue in scene["timeline"]:
                if cue["do"] == "show":
                    box = await page.evaluate(TEXT_BOX, cue["text"])
                    report.findings.extend(text_issues(sid, cue["text"], box, manifest[cue["text"]], label))
            shot = screens / f"{label}-{sid}.png"
            await page.screenshot(path=str(shot))
            report.screenshots.append(shot)
            if sid == script["scenes"][0]["id"]:
                report.findings.extend(style_issues(script["theme"]["style"],
                                                    await page.evaluate("window.__yaadein.style || null"), label))
            await page.click("[data-testid=continue]")

        try:
            await page.wait_for_selector("[data-testid=ending]", timeout=15000)
        except Exception:   # noqa: BLE001
            add(Issue(path=f"ending:{label}", rule="no_ending", message=f"the letter never appears"))
            return
        ending = await page.inner_text("[data-testid=ending]")
        ending_spec = script.get("ending") or {}
        for key in (ending_spec.get("text"), ending_spec.get("then")):
            if key and _norm(manifest[key]["value"].split("\n")[0]) not in _norm(ending):
                add(Issue(path=f"ending:{label}", rule="text_wrong", message=f"the ending doesn't show '{key}'"))
        await asyncio.sleep(1.5)
        shot = screens / f"{label}-ending.png"
        await page.screenshot(path=str(shot))
        report.screenshots.append(shot)
    finally:
        try:
            failed = await page.evaluate("window.__yaadein && window.__yaadein.photos ? window.__yaadein.photos.failed : []")
        except Exception:   # noqa: BLE001 (the page is gone: other findings say why)
            failed = []
        for url in list(dict.fromkeys(failed))[:3]:
            add(Issue(path=f"gift:{label}", rule="photo_not_loaded", message=f"a photo never loaded: {url}"))
        total = sum(sizes.values())
        report.loaded[label] = total
        if total > MAX_BYTES:
            add(Issue(path=f"gift:{label}", rule="too_heavy", message=(
                f"the gift loads {total / 1e6:.1f} MB (budget {MAX_BYTES / 1e6:.0f} MB): biggest files "
                + ", ".join(f"{k} ({v / 1e6:.1f} MB)" for k, v in sorted(sizes.items(), key=lambda x: -x[1])[:3]))))
        for url in list(dict.fromkeys(outside))[:3]:
            add(Issue(path=f"gift:{label}", rule="outside_request", message=f"the gift asks another host for {url}"))
        for e in list(dict.fromkeys(e for e in errors if not any(s in e for s in IGNORED_CONSOLE)))[:3]:
            add(Issue(path=f"gift:{label}", rule="console_error", message=f"error in the browser: {e[:200]}"))
        await page.close()


async def play(gift: Path, dist: Path, screens: Path, viewports: tuple[str, ...] = ("phone", "laptop")) -> PlayReport:
    from playwright.async_api import async_playwright

    screens.mkdir(parents=True, exist_ok=True)
    report = PlayReport()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(args=LAUNCH_ARGS)
        try:
            for label in viewports:
                await _play_one(browser, label, gift, dist, screens, report)
        finally:
            await browser.close()
    return report
