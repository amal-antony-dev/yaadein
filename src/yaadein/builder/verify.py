"""Step 5, Verify (DESIGN.md §4.3): the assembled gift is played headless like a recipient would, on a phone and a
laptop (verifier/playthrough.py), and what it finds is fixed where it can be.

- A scene with findings (the prop to touch is off screen, hidden or tiny when the camera settles; a text off the
  screen; a hint that can't be reached ...) goes back to the Director with its previous version and the findings,
  and is played again: at most MAX_ROUNDS rounds. A rewrite that breaks the script's own rules keeps the old one.
- Then: any BLOCKING finding left (the gift errors, gets stuck, a touch does nothing, a text is missing, it asks
  another host for something) fails the build. Warnings (framing, texts that don't fit) stay in the report for us
  and the sender's preview.
- The report and the screenshots (storage: builds/<build id>/screens/) are kept on the build.
"""

import asyncio
import logging
import tempfile
from pathlib import Path

from yaadein.builder import photos as photo_files
from yaadein.builder import editor, inspector, player_build
from yaadein.builder import script as S
from yaadein.builder.player_build import components_dir
from yaadein.builder.design import GiftDesign
from yaadein.builder.orchestrator import BuildFailed, StepContext, StepFailed
from yaadein.builder.state import Issue, VerifyReport
from yaadein.builder.verifier import playthrough
from yaadein.core import harness, storage
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q
from yaadein.core.schemas.scene import Scene

log = logging.getLogger(__name__)
MAX_ROUNDS = 2
CONTRADICTS = {"prop_missing", "hidden", "out_of_frame", "too_small", "cramped", "dead_interaction", "no_hint"}
_player: Path | None = None
_player_lock = asyncio.Lock()


async def player(build_id: int | None = None) -> Path:
    """The player build for a build: with the build's own components (the Author's) bundled in, built for it
    (builds/<id>/player); without any, the shared kit-only build, made once per process."""
    global _player
    own = components_dir(build_id) if build_id is not None else None
    if own is not None and own.is_dir() and any(own.iterdir()):
        return await asyncio.to_thread(player_build.build, storage.local_path(f"builds/{build_id}/player"), own)
    async with _player_lock:
        if _player is None:
            from yaadein.deployer.publish import build_player
            _player, _ = await asyncio.to_thread(build_player)
    return _player


def viewports(target: str) -> tuple[str, ...]:
    return ("phone", "laptop") if target == "both" else ("laptop",)


async def play_build(ctx: StepContext, target: str, editables: dict, out: Path) -> playthrough.PlayReport:
    script, manifest = S.assemble(ctx.state, target, editables)
    gift = out / "gift"
    gift.mkdir(parents=True)
    (gift / "scene.json").write_text(script.model_dump_json(by_alias=True, exclude_none=True))
    (gift / "manifest.json").write_text(manifest.model_dump_json())
    await photo_files.write_media(ctx.state.gift_id, ctx.state.texts.photo_uploads if ctx.state.texts else {}, gift)
    return await playthrough.play(gift, await player(ctx.build_id), out / "screens", viewports(target))


def by_scene(findings: list[Issue]) -> dict[str, list[Issue]]:
    """The findings of each scene (paths look like "scene2:phone:subject")."""
    out: dict[str, list[Issue]] = {}
    for f in findings:
        scene = f.path.split(":")[0]
        if scene.startswith("scene"):
            out.setdefault(scene, []).append(f)
    return out


async def rescript(ctx: StepContext, design: GiftDesign, found: dict[str, list[Issue]], round_: int) -> list[str]:
    """Each flagged scene written again with what the play-through found. Returns the scenes that changed."""
    changed: list[str] = []
    for i, s in enumerate(ctx.state.scenes):
        issues = found.get(f"scene{i + 1}")
        if not issues or s.script is None:
            continue
        before = Scene.model_validate(s.script)
        try:
            scene = await S.script_scene(ctx, i, design, S.required(s, ctx.state.components), before.title,
                                         feedback=(before, issues), key=f"scene{i}.verify{round_}")
        except StepFailed:
            harness.record("builder", "verify_rescript_failed", rule=issues[0].rule, round=round_)
            continue                   # the old version stays; its findings stay in the report
        s.script = scene.model_dump(mode="json", by_alias=True, exclude_none=True)
        s.issues = issues
        changed.append(f"scene{i + 1}")
        await ctx.save()
    return changed


async def step(ctx: StepContext) -> None:
    texts = ctx.state.texts
    if ctx.state.design is None or texts is None or not texts.manifest or "letter" not in texts.manifest["editables"]:
        raise BuildFailed("verify: the texts aren't written yet")
    gift = await db.fetchrow(Q.load_gift, ctx.state.gift_id)
    target = (gift["concepts_machine"] or {}).get("target") or "both"
    design = GiftDesign.model_validate({**ctx.state.design, "scenes": [s.design for s in ctx.state.scenes]})
    eds = texts.manifest["editables"]

    with tempfile.TemporaryDirectory(prefix="yaadein-verify-") as tmp:
        before: dict[str, set[str]] = {}       # scene -> the rules its rewrite was asked to fix
        for n in range(MAX_ROUNDS + 1):
            report = await play_build(ctx, target, eds, Path(tmp) / f"round{n}")
            harness.record("builder", "verified", rule=report.findings[0].rule if report.findings else "clean",
                           round=n, findings=len(report.findings), blocking=len(report.blocking))
            found = by_scene(report.findings)
            known = editor.lessons()
            for scene, rules in before.items():   # did the rewrite fix it? (the change protocol's pruner reads this)
                still = {i.rule for i in found.get(scene, [])}
                for rule in rules:
                    harness.record("builder", "repair_outcome", rule=rule, fixed=rule not in still, lesson=rule in known)
            if not found or n == MAX_ROUNDS:
                break
            changed = await rescript(ctx, design, found, n + 1)
            if not changed:
                break
            before = {sc: {i.rule for i in found[sc]} for sc in changed}
        keys = []
        for shot in report.screenshots:
            key = f"builds/{ctx.build_id}/screens/{shot.name}"
            storage.put(key, shot.read_bytes())
            keys.append(key)
        advisory = []
        if not report.blocking:   # the inspector's storyboard check: advisory, on the final play-through's phone shots
            shots = {p.name: p for p in report.screenshots}
            advisory = await inspector.storyboard(ctx, [
                (f"scene{i + 1}", sd, shots.get(f"phone-scene{i + 1}.png", Path("/nonexistent")))
                for i, sd in enumerate(design.scenes)])

    from yaadein.retrieval import learning
    for f in report.findings:        # retrieval learning: a problem with an element contradicts its chosen component
        bits = f.path.split(":")
        if len(bits) == 3 and f.rule in CONTRADICTS:
            await learning.contradicted(ctx.build_id, bits[2], f.rule)
    ctx.state.report = VerifyReport(ok=not report.blocking, findings=report.findings + advisory, screenshots=keys)
    if report.blocking:
        raise BuildFailed("verify: " + "; ".join(f.message for f in report.blocking[:3]))
