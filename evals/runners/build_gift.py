"""Eval: a Director design all the way to a playable gift (M3a slices 2-3). FICTIONAL inputs only.

    uv run python evals/runners/build_gift.py evals/results/<run>-director-design/designs/<file>.json

Runs the production Matcher and Script steps on a real design, then assembles a complete gift folder (scene.json +
manifest.json) that the player can play:  cd player && GIFT=<abs path to the gift folder> npm run dev

Components the kit doesn't have yet (M3a: built by hand) are replaced by STAND-INS, so the pipeline can be judged
end to end today; the report lists every one. This is a test of the pipeline, not the real gift:
  - the object the recipient touches: the "almost" base component, else a kit prop with the right gesture
    (tap: the snack packet, hold: the desk lamp)
  - any other missing object or effect: left out (lines placed on it move to a screen caption)
The closing letter and sign-off are written by the production texts step (Director draft + checker review).
Output in evals/results/<timestamp>-build-gift/ (git-ignored): gift/, report.md, steps.jsonl.
"""

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).parent))

from director_design import EvalContext  # noqa: E402
from yaadein.builder import letter as L  # noqa: E402
from yaadein.builder import match as M  # noqa: E402
from yaadein.builder import verify as V  # noqa: E402
from yaadein.builder.verifier import playthrough as PT  # noqa: E402
from yaadein.builder import script as S  # noqa: E402
from yaadein.builder.design import GiftDesign  # noqa: E402
from yaadein.builder.orchestrator import BuildFailed, StepFailed  # noqa: E402
from yaadein.builder.state import BuildState  # noqa: E402
from yaadein.builder.validate import validate  # noqa: E402
from yaadein.concepts.brief import build_brief  # noqa: E402
from yaadein.concepts.schemas import Concept  # noqa: E402
from yaadein.core import kit  # noqa: E402
from yaadein.core.schemas.scene import Editable, Ending, Manifest, Script  # noqa: E402

NAMES = ["Rohan", "Kavya", "Kavu"]
STAND_IN = {"tap": "kit:prop/snack_packet@1", "hold": "kit:prop/desk_lamp@1"}


def with_stand_ins(i: int, design: GiftDesign, m: M.SceneMatch, notes: list[str]) -> tuple[dict, object]:
    """needs for the script step, and the scene design with missing non-touched elements left out."""
    ds = design.scenes[i].model_copy(deep=True)
    needs, dropped = {}, set()
    for v in m.verdicts:
        if v.verdict == "fits":
            needs[v.element] = (v.component, v.params)
        elif v.verdict in ("almost", "no"):
            if v.element == ds.interaction.target:
                ref = v.component if v.verdict == "almost" else STAND_IN[ds.interaction.gesture]
                needs[v.element] = (ref, None)
                notes.append(f"scene {i}: touched '{v.element}' ({v.verdict}) -> stand-in {ref}")
            else:
                dropped.add(v.element)
                notes.append(f"scene {i}: '{v.element}' ({v.verdict}) left out")
    ds.objects = [o for o in ds.objects if o.id not in dropped]
    ds.effects = [e for e in ds.effects if e.id not in dropped]
    for line in ds.lines:
        if line.where in dropped:
            line.where = "screen_bottom"
    return needs, ds


async def main() -> None:
    design = GiftDesign.model_validate_json(Path(sys.argv[1]).read_text())
    fixed = json.loads((ROOT / "evals" / "concepts" / "rohan-kavu.json").read_text())
    concept = next((Concept.model_validate(c) for c in fixed["concepts"] if len(c["scenes"]) == len(design.scenes)), None)
    titles = [s.title for s in concept.scenes] if concept else []
    raw = json.loads((ROOT / "evals" / "briefs" / "rohan-kavu.json").read_text())
    brief = build_brief(raw["basics"], raw["answers"], raw["facts"])
    out = ROOT / "evals" / "results" / f"{datetime.now():%Y%m%d-%H%M}-build-gift"
    (out / "gift").mkdir(parents=True)
    ctx = EvalContext(0, BuildState(gift_id=uuid4(), concept_id=0))
    notes, scenes, planned, inputs = [], [], {}, []
    for i, scene in enumerate(design.scenes):
        m = await M.match_scene(ctx, i, scene, design.theme.style, NAMES, planned)
        planned.update({v.brief.name: v.brief.what for v in m.verdicts if v.brief and v.brief.name not in planned})
        needs, ds = with_stand_ins(i, design, m, notes)
        d2 = design.model_copy(update={"scenes": [*design.scenes[:i], ds, *design.scenes[i + 1:]]})
        inputs.append((d2, needs))
        try:
            s = await S.script_scene(ctx, i, d2, needs, titles[i] if i < len(titles) else "")
            scenes.append(s)
            print(f"scene {i}: scripted ({len(s.props)} props, {len(s.timeline)} cues)", flush=True)
        except StepFailed as e:
            notes.append(f"scene {i}: SCRIPT FAILED: {e}")
            print(f"scene {i}: FAILED {e}", flush=True)

    editables = {}
    for i, ds in enumerate(design.scenes):
        editables.update(S.lines_manifest(S.line_ids(i, ds)))
    try:
        drafted = await L.write_texts(ctx, brief, concept, design)
        editables.update({k: Editable.model_validate(v) for k, v in L.editables(drafted).items()})
        notes.append(f"letter: {len(drafted.letter)} chars; sign-off: {drafted.signoff!r}")
    except BuildFailed as e:
        notes.append(f"TEXTS FAILED: {e}")
        editables["letter"] = Editable(value="(the texts step failed) " + design.ending, kind="long-text",
                                       max_chars=900, source="drafted")
        editables["signoff"] = Editable(value="(no sign-off)", max_chars=40, source="drafted")
    manifest = Manifest(editables=editables)

    def write() -> Script:
        script = Script(format=1, player=S.player_version(), target="both", theme=S.theme_of(design), scenes=scenes,
                        ending=Ending(text="letter", style="kit:text/letter@1", then="signoff"))
        (out / "gift" / "scene.json").write_text(script.model_dump_json(by_alias=True, exclude_none=True, indent=1))
        (out / "gift" / "manifest.json").write_text(manifest.model_dump_json(indent=1))
        return script

    script = write()
    issues = validate(script, manifest, kit.catalogue()) if len(scenes) == len(design.scenes) else []

    # verify: play it (phone + laptop), rewrite flagged scenes with the findings, play again (the production loop)
    verify_log, framing = [], {}
    if len(scenes) == len(design.scenes) and not issues:
        dist = await V.player()
        for n in range(V.MAX_ROUNDS + 1):
            r = await PT.play(out / "gift", dist, out / f"screens-round{n}")
            framing = r.framing
            verify_log.append(f"round {n}: " + ("; ".join(f"{f.path} {f.rule}{' (BLOCKING)' if f.rule in PT.BLOCKING else ''}"
                                                          for f in r.findings) or "clean"))
            print(verify_log[-1], flush=True)
            found = V.by_scene(r.findings)
            if not found or n == V.MAX_ROUNDS:
                break
            for i in range(len(scenes)):
                if f"scene{i + 1}" not in found:
                    continue
                d2, needs = inputs[i]
                try:
                    scenes[i] = await S.script_scene(ctx, i, d2, needs, scenes[i].title, key=f"scene{i}.verify{n + 1}",
                                                     feedback=(scenes[i], found[f"scene{i + 1}"]))
                except StepFailed as e:
                    verify_log.append(f"  scene{i + 1}: rewrite failed, kept ({e})")
            write()
    with (out / "steps.jsonl").open("w") as f:
        for a in ctx.attempts:
            f.write(json.dumps(a, ensure_ascii=False) + "\n")
    report = [f"# Build-gift eval: {Path(sys.argv[1]).stem}", "",
              f"scenes scripted: {len(scenes)}/{len(design.scenes)}; whole-gift validator issues: {len(issues)}",
              f"model calls: {len(ctx.attempts)}; repairs: {sum(a['attempt'] > 1 for a in ctx.attempts)}; "
              f"tokens: {sum(a['tokens'] or 0 for a in ctx.attempts)}", "", "## Stand-ins and failures", *[f"- {n}" for n in notes],
              "", "## Validator issues", *[f"- {i}" for i in issues], "",
              "## Verify (play-through, rewrite flagged scenes)", *[f"- {v}" for v in verify_log],
              *[f"  - {k}: {v['onScreen']}/9 on screen, {v['seen']}/9 seen, {v['height']:.0%} tall" if v else f"  - {k}: not drawn"
                for k, v in framing.items()], "",
              "## The letter", "", editables["letter"].value, "", editables["signoff"].value, "",
              "## Texts attempts", *[f"- {a['key']} #{a['attempt']}: issues {a['rules'] or 'none'}"
                                     + (f"; findings {a['output']}" if a["key"].startswith("check") else "")
                                     for a in ctx.attempts if a.get("step") == "texts"], "",
              f"Play it: cd player && GIFT={out / 'gift'} npm run dev"]
    (out / "report.md").write_text("\n".join(report) + "\n")
    print("\n".join(report))


if __name__ == "__main__":
    asyncio.run(main())
