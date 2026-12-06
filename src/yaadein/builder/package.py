"""Step 6, Package (DESIGN.md §4.3): the verified gift as a publish-ready folder in storage, the same format a
hand-built gift has (M0), plus what the sender's preview needs.

    builds/<build id>/package/
        scene.json, manifest.json   the gift (validated once more)
        report.json                 the verifier's report (findings, screenshot keys)
        player/                     the player build the gift was verified with (the preview plays it, the
                                    publisher ships it)
        components/                 the gift's own components (gift:<kind>/<name>@draftN), if the Author made any
        media/                      the sender's photos the gift shows (p1.jpg ...), web copies (builder/photos.py)

The publisher publishes exactly this: the scene, the texts and the player that passed verification.
"""

import asyncio
import json
import tempfile
from pathlib import Path

from yaadein.builder import inspector, variety, verify
from yaadein.builder import photos as photo_files
from yaadein.builder.orchestrator import BuildFailed, StepContext
from yaadein.builder.player_build import components_dir
from yaadein.builder.script import assemble
from yaadein.builder.validate import validate
from yaadein.core import kit, storage
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q


def prefix(build_id: int) -> str:
    return f"builds/{build_id}/package"


def _store(pre: str, scene: str, manifest: str, report: str) -> None:
    storage.delete_prefix(pre)                  # a resumed step starts clean
    storage.put(f"{pre}/scene.json", scene.encode())
    storage.put(f"{pre}/manifest.json", manifest.encode())
    storage.put(f"{pre}/report.json", report.encode())


def _store_player(pre: str, dist) -> None:
    storage.put_tree(f"{pre}/player", dist)
    player = storage.local_path(f"{pre}/player")
    for p in {*player.rglob("*.map"), *player.glob("probe.html"), *player.glob("assets/probe-*")}:
        p.unlink(missing_ok=True)


async def step(ctx: StepContext) -> None:
    report = ctx.state.report
    texts = ctx.state.texts
    if report is None or not report.ok or texts is None or not texts.manifest:
        raise BuildFailed("package: the gift hasn't passed verification")
    gift = await db.fetchrow(Q.load_gift, ctx.state.gift_id)
    target = (gift["concepts_machine"] or {}).get("target") or "both"
    script, manifest = assemble(ctx.state, target, texts.manifest["editables"])
    issues = validate(script, manifest, kit.catalogue())
    if issues:
        raise BuildFailed(f"package: the gift doesn't validate: {issues[0].path}: {issues[0].message}")
    pre = prefix(ctx.build_id)
    await asyncio.to_thread(_store, pre, script.model_dump_json(by_alias=True, exclude_none=True),
                            manifest.model_dump_json(), json.dumps(report.model_dump(mode="json")))
    await asyncio.to_thread(_store_player, pre, await verify.player(ctx.build_id))
    if texts.photo_uploads:                     # the sender's photos the gift shows, as web copies (media/p1.jpg)
        with tempfile.TemporaryDirectory(prefix="yaadein-media-") as tmp:
            await photo_files.write_media(ctx.state.gift_id, texts.photo_uploads, Path(tmp))
            await asyncio.to_thread(storage.put_tree, f"{pre}/media", Path(tmp) / "media")
    own = components_dir(ctx.build_id)
    if own.is_dir():                            # the gift's own components travel with it (the publisher checks them)
        await asyncio.to_thread(storage.put_tree, f"{pre}/components", own)
    kit_refs = sorted(r for r in used_refs(script) if r.startswith("kit:"))
    report.findings += await inspector.variety(ctx.build_id, set(kit_refs))   # advisory, kept in the report
    report.findings += variety.same_camera(script)                               # advisory too
    await db.execute(Q.record_kit_uses, ctx.build_id, kit_refs)     # a verified use of each (the curator's stable rule)
    from yaadein.retrieval import learning
    await learning.verified(ctx.build_id, [gift[k] for k in ("sender_name", "recipient_name", "nickname") if gift[k]])
    await db.execute(Q.refresh_kit_use_counts, kit_refs)
    ctx.state.package = pre


def used_refs(script) -> set[str]:
    """Every component a script uses: environments, props, effects, cue components and text styles, transitions,
    music, the ending's style."""
    refs = {script.ending.style} if script.ending else set()
    if script.theme.music:
        refs.add(script.theme.music.use)
    for s in script.scenes:
        refs |= {s.environment.use, *(p.use for p in s.props), *(e.use for e in s.effects)}
        refs |= {x for c in s.timeline for x in (c.use, c.style) if x}
        if s.next:
            refs.add(s.next.use)
    return refs