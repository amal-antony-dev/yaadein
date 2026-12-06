"""Step 3, Script (DESIGN.md §4.3): the Director writes each scene's part of the scene description (§3.3), from the
scene's design and the components it was matched to (or that were built from its briefs).

The Director answers in a model-facing form of the scene format: every `params` object is a list of name/value
pairs (Gemini's developer API rejects free-form objects in response schemas); code converts the values with each
component's parameter types and builds the real Scene. Code then checks it with the scene validator (anchors, cues,
parameters, "can the scene be finished") and against the design and matches (the matched components are used, the
interaction is wired, every line is shown, there is a way to the next scene). Issues go back as precise
corrections. Scenes are scripted one at a time and saved as they pass, so a resumed build skips finished scenes.

The script step also starts the manifest: each on-screen line becomes an editable, word for word from the concept.
The theme comes from the design by code (music: the kit's first music track for now; matching music to the
design's mood comes with a bigger music kit).
"""

import json
import logging
from typing import Literal

from pydantic import BaseModel, ValidationError

from yaadein.builder import director, editor
from yaadein.builder import photos as photo_files
from yaadein.builder.design import GiftDesign, SceneDesign
from yaadein.builder.orchestrator import BuildFailed, StepContext, StepFailed
from yaadein.builder.state import Issue, TextsState
from yaadein.builder.validate import validate
from yaadein.concepts.schemas import Concept
from yaadein.core import kit
from yaadein.core.config import ROOT
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q
from yaadein.core.schemas.scene import Editable, Ending, Manifest, Music, Scene, Script, Theme, photo_params

log = logging.getLogger(__name__)
P = director.P
MAX_TOKENS = 4000
LETTER_STYLE = "kit:text/letter@1"
CAMERA_SECONDS = 5          # a camera move the Director gave no duration
EXAMPLE = ROOT / "library" / "gifts" / "chennai-mail" / "scene.json"   # fictional, hand-written (M0)


# ---- what the Director returns (the model-facing form of a Scene) -------------------------------------------------

class Param(BaseModel):
    name: str
    value: str                    # code converts: "true" -> true, "0.6" -> 0.6, words stay words


class UseOut(BaseModel):
    use: str
    params: list[Param] = []


class PropOut(UseOut):
    id: str
    at: str


class EffectOut(UseOut):
    id: str | None = None
    at: str | None = None


class CueOut(BaseModel):
    at: str
    do: Literal["camera", "show", "hint", "play", "effect", "allow_continue"]
    use: str | None = None
    from_anchor: str | None = None
    to: str | None = None
    around: str | None = None
    seconds: float | None = None
    degrees: float | None = None
    text: str | None = None
    style: str | None = None
    on: str | None = None
    target: str | None = None
    animation: str | None = None
    label: str | None = None
    params: list[Param] = []


class SceneOut(BaseModel):
    environment: UseOut
    props: list[PropOut] = []
    effects: list[EffectOut] = []
    timeline: list[CueOut]
    next: UseOut | None = None


def _value(raw: str, spec: dict):
    t = spec.get("type")
    v = raw.strip()
    if t == "boolean" or v.lower() in ("true", "false"):
        return v.lower() in ("true", "yes", "1")
    if t in ("number", "integer"):
        try:
            n = float(v)
            return int(n) if t == "integer" or (n.is_integer() and "." not in v) else n
        except ValueError:
            return v               # the validator reports it
    return v


def _params(ref: str | None, params: list[Param]) -> dict:
    c = kit.catalogue().get(ref or "")
    props = c.params.get("properties", {}) if c else {}
    return {p.name: _value(p.value, props.get(p.name, {})) for p in params}


def to_scene(out: SceneOut, scene_id: str, title: str, signature: bool) -> Scene:
    """The real Scene (raises ValidationError if the shape is wrong)."""
    use = lambda u: {"use": u.use, "params": _params(u.use, u.params)}  # noqa: E731
    cues = []
    for c in out.timeline:
        cue = {k: v for k, v in c.model_dump(exclude={"params", "from_anchor"}).items() if v is not None}
        if c.from_anchor:
            cue["from"] = c.from_anchor
        if c.params:
            cue["params"] = _params(c.use, c.params)
        if c.do == "camera" and c.seconds is None:   # a formatting gap, not a choice: code fills it, no repair
            cue["seconds"] = CAMERA_SECONDS
        cues.append(cue)
    return Scene.model_validate({
        "id": scene_id, "title": title, "signature": signature, "environment": use(out.environment),
        "props": [{"id": p.id, "at": p.at, **use(p)} for p in out.props],
        "effects": [{**({"id": e.id} if e.id else {}), **({"at": e.at} if e.at else {}), **use(e)} for e in out.effects],
        "timeline": cues, "next": use(out.next) if out.next else None})


def from_scene(s: Scene) -> dict:
    """A real Scene in the model-facing form (for the worked example in the prompt)."""
    pairs = lambda d: [{"name": k, "value": json.dumps(v) if not isinstance(v, str) else v} for k, v in d.items()]  # noqa: E731
    use = lambda u: {"use": u.use, "params": pairs(u.params)}  # noqa: E731
    cues = []
    for c in s.timeline:
        d = c.model_dump(exclude_none=True, exclude={"params", "from_"})
        if c.from_:
            d["from_anchor"] = c.from_
        if c.params:
            d["params"] = pairs(c.params)
        cues.append(d)
    return {"environment": use(s.environment), "props": [{"id": p.id, "at": p.at, **use(p)} for p in s.props],
            "effects": [{k: v for k, v in {"id": e.id, "at": e.at, **use(e)}.items() if v} for e in s.effects],
            "timeline": cues, **({"next": use(s.next)} if s.next else {})}


# ---- what each scene must use ---------------------------------------------------------------------------------------

def required(scene_state, components: dict) -> dict[str, tuple[str, dict | None]]:
    """element id -> (component ref, matched params or None to choose). Elements drawn by the setting are left out."""
    out = {}
    for v in scene_state.matches:
        if v["verdict"] == "fits":
            out[v["element"]] = (v["component"], v.get("params") or {})
        elif v["verdict"] in ("almost", "no"):
            c = components.get(v.get("build", ""))
            if c is None or c.status != "done" or not c.ref:
                raise BuildFailed(f"script: '{v['element']}' has no built component yet")
            out[v["element"]] = (c.ref, None)
    return out


def line_ids(index: int, scene: SceneDesign) -> dict[str, str]:
    return {f"scene{index + 1}.line{j + 1}": line.text for j, line in enumerate(scene.lines)}


def lines_manifest(lines: dict[str, str]) -> dict[str, Editable]:
    """Each on-screen line as an editable: the concept's words, with room for the sender's own tweaks."""
    return {eid: Editable(value=t, kind="short-text", max_chars=min(140, max(60, len(t) + 30)), max_lines=2,
                          source="concept") for eid, t in lines.items()}


def theme_of(design: GiftDesign) -> Theme:
    music = next((c for c in kit.catalogue().values() if c.kind == "music" and c.status == "stable" and kit.current(c)), None)
    t = design.theme
    return Theme(palette=t.palette, lighting=t.lighting, style=t.style, font=t.font,
                 music=Music(use=music.ref, volume=0.6) if music else None)


def player_version() -> str:
    return json.loads((ROOT / "player" / "package.json").read_text())["version"]


def assemble(state, target: str, editables: dict[str, dict]) -> tuple[Script, Manifest]:
    """The whole gift from a build state: every scripted scene, the theme, the closing letter, the manifest.
    Raises ValidationError if a stored piece doesn't fit the format."""
    design = GiftDesign.model_validate({**state.design, "scenes": [s.design for s in state.scenes]})
    script = Script(format=1, player=player_version(), target=target, theme=theme_of(design),
                    scenes=[Scene.model_validate(s.script) for s in state.scenes],
                    ending=Ending(text="letter", style=LETTER_STYLE, then="signoff"))
    photos = (state.texts.manifest or {}).get("photos", {}) if state.texts else {}
    return script, Manifest.model_validate({"editables": editables, "photos": photos})


# ---- code checks --------------------------------------------------------------------------------------------------

def scene_issues(scene: Scene, design_scene: SceneDesign, needs: dict[str, tuple[str, dict | None]],
                 lines: dict[str, str], theme: Theme, last: bool) -> list[Issue]:
    issues: list[Issue] = []
    add = lambda path, rule, msg: issues.append(Issue(path=path, rule=rule, message=msg))  # noqa: E731
    # the scene validator, on a one-scene script (only this scene's signature count is meaningless here); the photos
    # it may show are the ones its design gives its objects
    one = Script(format=1, player=player_version(), target="both", theme=theme,
                 scenes=[scene.model_copy(update={"signature": True})], ending=None)
    shown = {o.photo.lower(): {"file": f"media/{o.photo.lower()}.jpg", "width": 4, "height": 3}
             for o in design_scene.objects if o.photo}
    for i in validate(one, Manifest(editables=lines_manifest(lines), photos=shown), kit.catalogue()):
        if i.rule not in ("signature_count", "unused_photo"):
            add(i.path, i.rule, i.message)

    setting = design_scene.setting.id
    if setting in needs and scene.environment.use != needs[setting][0]:
        add("environment", "use_matched", f"the environment must be {needs[setting][0]} (matched to the design)")
    props = {p.id: p for p in scene.props}
    effects_used = {e.use for e in scene.effects} | {c.use for c in scene.timeline if c.do == "effect"}
    for o in design_scene.objects:
        if o.id in needs and (o.id not in props or props[o.id].use != needs[o.id][0]):
            add("props", "use_matched", f"'{o.id}' must be a prop with id '{o.id}' using {needs[o.id][0]}")
    for e in design_scene.effects:
        if e.id in needs and needs[e.id][0] not in effects_used:
            add("effects", "use_matched", f"the effect '{e.id}' must use {needs[e.id][0]} (scene-wide in "
                                          f"effects, or played by an effect cue)")
    if "camera" in needs and not any(c.do == "camera" and c.use == needs["camera"][0] for c in scene.timeline):
        add("timeline", "use_matched", f"the camera move must use {needs['camera'][0]}")
    act = design_scene.interaction
    if not any(c.at == f"{act.gesture}:{act.target}" for c in scene.timeline):
        add("timeline", "interaction", f"the recipient's {act.gesture} on '{act.target}' must trigger cues "
                                       f"(at: \"{act.gesture}:{act.target}\")")
    if not any(c.do == "hint" and c.target == act.target and (c.label or "tap") == act.gesture for c in scene.timeline):
        add("timeline", "hint", f"show a hint on '{act.target}' with label \"{act.gesture}\" so the recipient "
                                f"knows what to do")
    shown = {c.text for c in scene.timeline if c.do == "show"}
    for eid in lines:
        if eid not in shown:
            add("timeline", "line_not_shown", f"show the text '{eid}' (\"{lines[eid]}\") with a show cue")
    if not last and scene.next is None:
        add("next", "no_transition", "this isn't the last scene: give it a transition to the next ('next')")
    return issues


# ---- the step -----------------------------------------------------------------------------------------------------

def _card(ref: str) -> dict:
    c = kit.catalogue()[ref]
    out = {"ref": ref, "does": c.description}
    params = c.params.get("properties", {})
    if params:
        out["params"] = {n: s.get("enum") or s.get("type", "any") for n, s in params.items()}
    if c.anchors:
        out["anchors"] = {n: a.kind + (f" {a.size[0]}x{a.size[1]}m holds {a.holds}" if a.size else "")
                          for n, a in c.anchors.items()}
    if c.footprint:
        out["footprint_m"] = c.footprint
    if c.animations:
        out["animations"] = c.animations
    return out


def _example() -> str:
    first = Script.model_validate_json(EXAMPLE.read_text()).scenes[0]
    return json.dumps(from_scene(first), ensure_ascii=False)


def prompt(index: int, design_scene: SceneDesign, needs: dict, lines: dict[str, str], theme: Theme, last: bool) -> tuple[str, str]:
    by_kind = lambda kind: [c.ref for c in kit.catalogue().values() if c.kind == kind and c.status == "stable" and kit.current(c)]  # noqa: E731
    must = "\n".join(f"- {eid}: {ref}" + (f" with params {json.dumps(p)}" if p else " (choose its params)")
                     for eid, (ref, p) in needs.items())
    cards = [_card(ref) for ref in dict.fromkeys(r for r, _ in needs.values())]
    texts = [_card(r) for r in by_kind("text")]
    transitions = [_card(r) for r in by_kind("transition")]
    user = P.render("script_user", n=index + 1, design=design_scene.model_dump_json(indent=1), must=must,
                    cards=json.dumps(cards, ensure_ascii=False), texts=json.dumps(texts, ensure_ascii=False),
                    transitions=json.dumps(transitions, ensure_ascii=False),
                    lines="\n".join(f"- {eid}: \"{t}\"" for eid, t in lines.items()), style=theme.style,
                    last="This is the LAST scene: no 'next' (the closing letter follows)." if last else
                    "Give it a 'next' transition to the following scene.")
    return P.render("script_system", example=_example()), user


async def script_scene(ctx: StepContext, index: int, design: GiftDesign, needs: dict, title: str,
                       feedback: tuple[Scene, list[Issue]] | None = None, key: str | None = None) -> Scene:
    """feedback: a previous version of this scene and what playing it found (the verify step), to fix."""
    ds = design.scenes[index]
    lines = line_ids(index, ds)
    theme = theme_of(design)
    last = index == len(design.scenes) - 1
    system, user = prompt(index, ds, needs, lines, theme, last)
    if feedback:
        before, found = feedback
        user += "\n\n" + P.render("script_feedback", before=json.dumps(from_scene(before), ensure_ascii=False),
                                   found=editor.summary(found))

    def check(out: SceneOut) -> list[Issue]:
        try:
            scene = pin_photos(to_scene(out, f"scene{index + 1}", title, ds.signature), needs)
        except ValidationError as e:
            return director.schema_issues(e, "scene")
        return scene_issues(scene, ds, needs, lines, theme, last)

    out = await director.ask(ctx, "script", key or f"scene{index}", system, user, SceneOut, check, MAX_TOKENS,
                             temperature=0.4)
    return pin_photos(to_scene(out, f"scene{index + 1}", title, ds.signature), needs)


def pin_photos(scene: Scene, needs: dict[str, tuple[str, dict | None]]) -> Scene:
    """Code sets each photo prop's photo, as matched: the model can't drop or swap a sender's photo."""
    cat = kit.catalogue()
    for p in scene.props:
        ref, fixed = needs.get(p.id, (None, None))
        c = cat.get(p.use)
        if fixed and c is not None and p.use == ref:
            p.params.update({n: fixed[n] for n in photo_params(c) if n in fixed})
    return scene


async def step(ctx: StepContext) -> None:
    if ctx.state.design is None or not ctx.state.scenes:
        raise BuildFailed("script: there is no design")
    design = GiftDesign.model_validate({**ctx.state.design, "scenes": [s.design for s in ctx.state.scenes]})
    row = await db.fetchrow(Q.get_concept, ctx.state.concept_id, ctx.state.gift_id)
    titles = [s.title for s in Concept.model_validate(row["data"]).scenes] if row else []
    manifest: dict[str, dict] = {}
    for i, s in enumerate(ctx.state.scenes):
        manifest.update({k: e.model_dump() for k, e in lines_manifest(line_ids(i, design.scenes[i])).items()})
        if s.script is not None:          # scripted before a resume: keep it
            continue
        try:
            scene = await script_scene(ctx, i, design, required(s, ctx.state.components),
                                       titles[i] if i < len(titles) else "")
        except StepFailed as e:
            raise BuildFailed(f"script: scene {i} still breaks rules after repairs ({e})") from None
        s.script = scene.model_dump(mode="json", by_alias=True, exclude_none=True)
        await ctx.save()                  # each finished scene survives a crash
    brief = await _brief(ctx)
    photos, captions, uploads = await photo_files.manifest_part(ctx.state.gift_id, [s.script for s in ctx.state.scenes],
                                                      brief.photos)
    manifest.update(captions)
    ctx.state.texts = TextsState(manifest={"editables": manifest, "photos": photos}, photo_uploads=uploads)


async def _brief(ctx: StepContext):
    from yaadein.concepts.brief import load_brief
    async with db.acquire() as conn:
        return await load_brief(conn, ctx.state.gift_id)
