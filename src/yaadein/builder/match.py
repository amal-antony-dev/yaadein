"""Step 2, Match (DESIGN.md §4.3, M3a's simple matcher): for every designed element, does the kit already have it?

Per scene, one model call compares the scene's elements (setting, objects, effects, camera) with the kit's cards of
those kinds and gives each a verdict:
  fits              a kit component, with parameter values that realise this element
  part_of_setting   the matched environment already draws it (a seat in a train carriage): nothing to build
  almost            a kit component that is close but lacks something: a new version is needed
  no                nothing close: a new component is needed
Code checks every verdict (the component exists and is the right kind, parameters pass its schema, the touched
object is a real prop), and every "almost"/"no" becomes a component brief with NO personal content: the same need
in several scenes becomes one brief. Step 2b (build_components) pauses the build until those exist.

With a kit of tens of components every card of the right kind is a candidate (find_kit_candidates); the
retrieval + rerank matcher (M4) keeps the same interface.
"""

import asyncio
import json
import logging
import re
from pathlib import Path
from typing import Literal

import jsonschema
from pydantic import BaseModel, ValidationError

from yaadein.builder.design import GiftDesign, SceneDesign
from yaadein.builder.orchestrator import BuildFailed, Made, Pause, StepContext, StepFailed, attempt
from yaadein.builder.state import ComponentBrief, ComponentState, Issue
from yaadein.concepts.brief import load_brief
from yaadein.core import harness, kit, llm, models
from yaadein.core.config import settings
from yaadein.core.db import pool as db
from yaadein.core.prompts import load_prompts
from yaadein.core.schemas.scene import KitComponent, photo_params

log = logging.getLogger(__name__)
P = load_prompts(Path(__file__).parent / "prompts" / "matcher.yaml")
WAIT = 180.0
MAX_TOKENS = 2500
SLUG = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
KIND = {"setting": "env", "object": "prop", "effect": "fx", "camera": "cam"}


# ---- what the matcher returns -------------------------------------------------------------------------------------

class BriefDraft(BaseModel):
    """A component brief as the matcher drafts it: general enough to reuse, nothing personal."""
    name: str                       # the new component's name, lowercase_with_underscores ("coffee_tumblers")
    what: str                       # what it is, how it looks and behaves; no people's names, no private details
    params: dict[str, str] = {}     # parameter name -> what it controls
    animations: list[str] = []      # e.g. "open", "brighten"
    anchors: dict[str, str] = {}    # environments: named spots it must provide -> what each is for
    sits_on: str = ""               # props: what it sits on ("a small table top, about 0.3 m wide")


class Verdict(BaseModel):
    element: str                    # the element id from the design ("camera" for the scene's camera move)
    verdict: Literal["fits", "part_of_setting", "almost", "no"]
    component: str | None = None    # fits / almost: the kit component (kit:prop/snack_packet@1)
    params: dict = {}               # fits: the parameter values
    missing: str = ""               # almost: what the component lacks
    brief: BriefDraft | None = None  # almost / no


class SceneMatch(BaseModel):
    verdicts: list[Verdict]


# ---- the kit, as the matcher sees it ------------------------------------------------------------------------------

def find_kit_candidates(kind: str) -> list[KitComponent]:
    """Every usable kit component of this kind (the fallback when there is no search index)."""
    return [c for c in kit.catalogue().values() if c.kind == kind and c.status in ("stable", "candidate")]


def photo_components() -> list[KitComponent]:
    """The kit's props that show a photo: the only ones an object with a photo may use (the Author doesn't make
    photo components: a photo is personal media, drawn only by reviewed kit code)."""
    return [c for c in find_kit_candidates("prop") if photo_params(c)]


def photo_of(scene: SceneDesign) -> dict[str, str]:
    """element id -> the photo id it shows ("p1"), for this scene's objects with a photo."""
    return {o.id: o.photo.lower() for o in scene.objects if o.photo}


async def candidates(scene: SceneDesign, style: str, log: list[dict] | None = None) -> dict[str, list[KitComponent]]:
    """Per role, the kit components worth showing for this scene (M4): for each element, the top retrieved ones
    (retrieval.Index.search), merged. Cameras are few: all of them. No index (the kit table isn't synced): all."""
    from yaadein import retrieval
    ix = await retrieval.index()
    if ix is None:
        harness.record("builder", "retrieval_unavailable", rule="no_index")
        return {role: find_kit_candidates(KIND[role]) for role in ("setting", "object", "effect", "camera")}
    cat = kit.catalogue()
    out: dict[str, list[KitComponent]] = {"camera": find_kit_candidates("cam")}
    for eid, role, what in elements(scene):
        if role == "camera":
            continue
        hits = await asyncio.to_thread(ix.search, what, KIND[role], style)
        if log is not None:             # what retrieval showed for this element (retrieval learning)
            log.append({"element": eid, "kind": KIND[role], "query": what,
                        "shown": [{"ref": h.ref, "rank": r, "score": round(h.score, 3)} for r, h in enumerate(hits, 1)]})
        found = [cat[h.ref] for h in hits if h.ref in cat]
        out.setdefault(role, [])
        out[role] += [c for c in found if c not in out[role]]
    for role in ("setting", "object", "effect"):
        out.setdefault(role, [])
    if photo_of(scene):                  # an object with a photo: every photo component is a candidate
        out["object"] += [c for c in photo_components() if c not in out["object"]]
    return out


def card(c: KitComponent) -> dict:
    """A compact card: what the matcher needs to judge fit and choose parameters."""
    params = {}
    for name, spec in c.params.get("properties", {}).items():
        params[name] = spec.get("enum") or spec.get("type", "any")
    out = {"ref": c.ref, "does": c.description, "params": params}
    if c.shows:
        out["shows"] = c.shows
    if c.anchors:
        out["spots"] = {n: a.kind for n, a in c.anchors.items() if not n.endswith(".view")}
    if c.animations:
        out["animations"] = c.animations
    if c.footprint:
        out["footprint_m"] = c.footprint
    return out


def elements(scene: SceneDesign) -> list[tuple[str, str, str]]:
    """(element id, role, description) for everything in a designed scene that needs a component."""
    out = [(scene.setting.id, "setting", f"{scene.setting.what} ({scene.setting.time_of_day}"
            + (f"; {', '.join(scene.setting.details)}" if scene.setting.details else "") + ")")]
    out += [(o.id, "object", o.what + (f" [does: {'; '.join(o.does)}]" if o.does else "")
             + (" [shows one of the sender's photos]" if o.photo else "")) for o in scene.objects]
    out += [(e.id, "effect", e.what + (f" [does: {'; '.join(e.does)}]" if e.does else "")) for e in scene.effects]
    out.append(("camera", "camera", scene.camera))
    return out


# ---- code checks --------------------------------------------------------------------------------------------------

def match_issues(m: SceneMatch, scene: SceneDesign, names: list[str]) -> list[Issue]:
    issues: list[Issue] = []
    add = lambda path, rule, msg: issues.append(Issue(path=path, rule=rule, message=msg))  # noqa: E731
    cat = kit.catalogue()
    wanted = {eid: role for eid, role, _ in elements(scene)}
    got = [v.element for v in m.verdicts]
    for eid in wanted:
        if got.count(eid) != 1:
            add("verdicts", "one_verdict_each", f"give exactly one verdict for '{eid}' (got {got.count(eid)})")
    for eid in got:
        if eid not in wanted:
            add("verdicts", "unknown_element", f"'{eid}' is not an element of this scene: {sorted(wanted)}")
    setting_verdict = next((v.verdict for v in m.verdicts if v.element == scene.setting.id), None)
    photos = photo_of(scene)

    for i, v in enumerate(m.verdicts):
        p, role = f"verdicts[{i}] ({v.element})", wanted.get(v.element)
        if role is None:
            continue
        if v.verdict in ("fits", "almost"):
            c = cat.get(v.component or "")
            if c is None:
                add(p, "unknown_component", f"'{v.component}' is not in the kit; use a ref from the cards, or 'no'")
            elif c.kind != KIND[role]:
                add(p, "wrong_kind", f"{v.component} is a {c.kind}; a {role} needs a {KIND[role]}")
            elif v.verdict == "fits":
                given = {**v.params, **{n: photos[v.element] for n in photo_params(c)[:1]}} if v.element in photos \
                    else v.params
                try:
                    jsonschema.validate(given, c.params)
                except jsonschema.ValidationError as e:
                    add(p, "bad_params", f"params for {c.ref}: {e.message}")
        if v.element in photos and (v.verdict != "fits" or not photo_params(cat.get(v.component or "") or _NONE)):
            add(p, "photo_component", f"'{v.element}' shows one of the sender's photos: it must FIT one of the photo "
                                      f"components ({', '.join(c.ref for c in photo_components())}); leave its "
                                      f"photo parameter out, code sets it")
        elif v.element not in photos and v.verdict in ("fits", "almost") and photo_params(cat.get(v.component or "") or _NONE):
            add(p, "photo_component", f"{v.component} shows a photo, but '{v.element}' has none: choose another")
        if v.verdict == "part_of_setting":
            if role not in ("object", "effect"):
                add(p, "part_of_setting", "only objects and effects can be part of the setting")
            elif setting_verdict not in ("fits", "almost"):
                add(p, "part_of_setting", "nothing can be part of the setting when the setting itself has no "
                                          "component (its verdict is 'no')")
            elif v.element == scene.interaction.target:
                add(p, "touched_object", "the object the recipient touches must be its own prop, not part of the "
                                         "setting: give it 'fits', 'almost' or 'no'")
        if v.verdict in ("almost", "no"):
            b = v.brief
            if b is None:
                add(p, "brief_missing", "'almost' and 'no' need a brief for building it")
                continue
            if len(b.name) > 40:
                add(p, "brief_name", f"brief name '{b.name}' is {len(b.name)} characters; shorten it to 40 at most "
                                     f"(e.g. '{'_'.join(b.name.split('_')[:3])}')")
            elif not SLUG.match(b.name):
                add(p, "brief_name", f"brief name '{b.name}' must be lowercase letters, digits and underscores, "
                                     f"starting with a letter")
            if len(b.what.split()) < 6:
                add(p, "brief_vague", "the brief's 'what' must say what it is, how it looks and how it behaves")
            text = json.dumps(b.model_dump(), ensure_ascii=False).lower()
            leaked = [n for n in names if n and re.search(rf"\b{re.escape(n.lower())}\b", text)]
            if leaked:
                add(p, "personal_content", f"the brief must not name the people ({', '.join(leaked)}): describe "
                                           f"the thing in general words, so it can be reused in any gift")
            shown = _shown_by_setting(v.element, b.name, setting_component(m, scene))
            if shown and v.element != scene.interaction.target:
                add(p, "check_shows", f"the setting's component already shows \"{shown}\"; if that is this element, "
                                      f"give it 'part_of_setting' instead of a new component")
            if v.verdict == "almost" and not v.missing:
                add(p, "missing_unsaid", "say what the component lacks")
    for head, group in _split_objects(m).items():
        add("verdicts", "split_object", f"{', '.join(group)} look like parts of one {head}: one object the recipient "
                                        f"sees as one thing is ONE brief (merge them, listing what it needs); if they "
                                        f"really are separate objects, name them so")
    return issues


_NONE = KitComponent(id="kit:prop/none", version=0, kind="prop", description="")

GENERIC = {"low", "poly", "lowpoly", "small", "big", "large", "little", "warm", "soft", "glowing", "simple", "old",
           "wooden", "golden", "the", "a"}
SPLIT_AT = 3     # three or more briefs naming the same thing first: a scooter became seat, handlebars, front, basket


def _split_objects(m: SceneMatch) -> dict[str, list[str]]:
    """Briefs in one scene whose names start with the same (non-generic) word, SPLIT_AT or more of them."""
    groups: dict[str, list[str]] = {}
    for v in m.verdicts:
        if v.brief is None:
            continue
        words = [w for w in v.brief.name.split("_") if w and w not in GENERIC]
        if words:
            groups.setdefault(words[0], []).append(v.brief.name)
    return {h: g for h, g in groups.items() if len(g) >= SPLIT_AT}


GENERIC = {"low", "poly", "small", "big", "soft", "the", "a", "of", "with", "and", "on", "in", "at"}


def setting_component(m: SceneMatch, scene: SceneDesign) -> KitComponent | None:
    v = next((v for v in m.verdicts if v.element == scene.setting.id and v.verdict in ("fits", "almost")), None)
    return kit.catalogue().get(v.component or "") if v else None


def _shown_by_setting(element: str, brief_name: str, env: KitComponent | None) -> str | None:
    """The item of the environment's "shows" list that this element seems to be: every meaningful word of its id
    (or its brief's name) appears in that item. A precise nudge, not a guess: the model can keep its verdict only by
    choosing a name that says how it differs."""
    if env is None:
        return None
    for name in (element, brief_name):
        words = {w for w in name.split("_") if w and w not in GENERIC}
        if len(words) < 2:
            continue
        for item in env.shows:
            text = set(re.findall(r"[a-z]+", item.lower()))
            if words <= text:
                return item
    return None


# ---- turning verdicts into component briefs -----------------------------------------------------------------------

def briefs_from(matches: list[tuple[int, SceneMatch]], design: GiftDesign) -> dict[str, ComponentBrief]:
    return plan_components(matches, design)[0]


def plan_components(matches: list[tuple[int, SceneMatch]], design: GiftDesign
                    ) -> tuple[dict[str, ComponentBrief], dict[tuple[int, str], str]]:
    """Every almost/no as a brief; the same component needed in several scenes becomes one brief (by name, by the
    kit component it would extend, or by a near-identical description), with everything each use needs.
    Also returns which brief each (scene, element) ends up as, for the script step."""
    out: dict[str, ComponentBrief] = {}
    base_name: dict[str, str] = {}
    uses: dict[tuple[int, str], str] = {}
    for scene_no, m in matches:
        roles = {eid: role for eid, role, _ in elements(design.scenes[scene_no])}
        for v in m.verdicts:
            if v.verdict not in ("almost", "no") or v.brief is None:
                continue
            b = v.brief
            name = base_name.get(v.component or "", b.name) if v.verdict == "almost" else b.name
            if v.verdict == "almost" and v.component:
                base_name.setdefault(v.component, name)
            uses[(scene_no, v.element)] = name
            kind = KIND[roles[v.element]]
            if name not in out:
                out[name] = ComponentBrief(id=name, kind=kind, what=b.what, params=dict(b.params),
                                           animations=list(b.animations), anchors=dict(b.anchors),
                                           sits_on=b.sits_on or None, style=design.theme.style,
                                           base=v.component if v.verdict == "almost" else None, used_in=[scene_no])
                if v.verdict == "almost" and v.missing:
                    out[name].what += f" (extends {v.component}: {v.missing})"
                continue
            _merge(out[name], b.params, b.animations, b.anchors, [scene_no])
    kept, alias = _merge_near_duplicates(out)
    return kept, {k: alias.get(n, n) for k, n in uses.items()}


def _merge(into: ComponentBrief, params: dict, animations: list, anchors: dict, used_in: list[int]) -> None:
    into.params.update({k: d for k, d in params.items() if k not in into.params})
    into.animations += [a for a in animations if a not in into.animations]
    into.anchors.update({k: d for k, d in anchors.items() if k not in into.anchors})
    into.used_in = sorted(set(into.used_in) | set(used_in))


SIMILAR = 0.7   # word overlap (Jaccard) above which two briefs of the same kind are the same thing


def _words(b: ComponentBrief) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", f"{b.id.replace('_', ' ')} {b.what}".lower()) if w not in GENERIC and len(w) > 2}


def _merge_near_duplicates(briefs: dict[str, ComponentBrief]) -> tuple[dict[str, ComponentBrief], dict[str, str]]:
    """Models don't reliably reuse a name across scenes ("star_particle_3" and "glowing_star_particle", described
    word for word the same). Code merges briefs of the same kind, extending the same base, whose words mostly
    overlap: the first one keeps its name and takes the others' parameters, animations and scenes."""
    kept: dict[str, ComponentBrief] = {}
    alias: dict[str, str] = {}               # merged name -> the name it was merged into
    for name, b in briefs.items():
        twin = next((k for k in kept.values() if k.kind == b.kind and k.base == b.base
                     and (lambda a, c: len(a & c) / max(1, len(a | c)))(_words(k), _words(b)) >= SIMILAR), None)
        if twin is None:
            kept[name] = b
        else:
            _merge(twin, b.params, b.animations, b.anchors, b.used_in)
            alias[name] = twin.id
    return kept, alias


# ---- the step -----------------------------------------------------------------------------------------------------

def prompt(scene: SceneDesign, style: str, planned: dict[str, str] | None = None,
           shown: dict[str, list[KitComponent]] | None = None) -> tuple[str, str]:
    """shown: the components to show per role (candidates()); default: the whole kit."""
    shown = shown or {role: find_kit_candidates(KIND[role]) for role in ("setting", "object", "effect", "camera")}
    cards = {role: [card(c) for c in comps] for role, comps in shown.items()}
    listing = "\n".join(f"- {eid} ({role}){' [THE RECIPIENT TOUCHES THIS]' if eid == scene.interaction.target else ''}: "
                        f"{what}" for eid, role, what in elements(scene))
    user = P.render("match_user", elements=listing, style=style,
                    interaction=f"{scene.interaction.gesture} {scene.interaction.target}: {scene.interaction.result}",
                    envs=json.dumps(cards["setting"], ensure_ascii=False), props=json.dumps(cards["object"], ensure_ascii=False),
                    fx=json.dumps(cards["effect"], ensure_ascii=False), cams=json.dumps(cards["camera"], ensure_ascii=False),
                    planned="\n".join(f"- {n}: {w}" for n, w in (planned or {}).items()) or "(none yet)")
    return P.render("match_system"), user


async def match_scene(ctx: StepContext, index: int, scene: SceneDesign, style: str, names: list[str],
                      planned: dict[str, str] | None = None, log: list[dict] | None = None) -> SceneMatch:
    """planned: briefs from earlier scenes (name -> what), so the same thing keeps the same name and merges.
    log: filled with what retrieval showed per element."""
    system, user = prompt(scene, style, planned, await candidates(scene, style, log))
    model = models.first("matcher")
    messages = [{"role": "user", "content": user}]
    last = {"raw": ""}

    async def produce(issues: list[Issue]) -> Made:
        if issues:
            messages.extend([{"role": "assistant", "content": last["raw"]},
                             {"role": "user", "content": P.render("repair", issues="\n".join(
                                 f"- {i.path}: {i.message}" for i in issues))}])
        r = await llm.complete_json(model, system, messages, SceneMatch, temperature=0.2, max_wait=WAIT,
                                    max_tokens=MAX_TOKENS)
        last["raw"] = r.raw
        return Made(output=r.raw, model=model, tokens=r.tokens, seconds=r.seconds)

    def check(raw: str) -> list[Issue]:
        try:
            return match_issues(SceneMatch.model_validate_json(raw), scene, names)
        except ValidationError as e:
            return [Issue(path=".".join(map(str, err["loc"])) or "match", rule="schema", message=err["msg"])
                    for err in e.errors()[:8]]

    return SceneMatch.model_validate_json(await attempt(ctx, "match", f"scene{index}", produce, check))


async def step(ctx: StepContext) -> None:
    if ctx.state.design is None or not ctx.state.scenes:
        raise BuildFailed("match: there is no design to match")
    design = GiftDesign.model_validate({**ctx.state.design, "scenes": [s.design for s in ctx.state.scenes]})
    async with db.acquire() as conn:
        brief = await load_brief(conn, ctx.state.gift_id)
    names = [brief.basics.get(k) or "" for k in ("sender_name", "recipient_name", "nickname")]
    kit.catalogue.cache_clear()          # components built by hand since the process started count
    matches, planned = [], {}
    from yaadein.retrieval import learning
    for i, scene in enumerate(design.scenes):   # one scene at a time: the small model's free-tier limits
        log: list[dict] = []
        try:
            m = await match_scene(ctx, i, scene, design.theme.style, names, planned, log)
        except StepFailed as e:
            raise BuildFailed(f"match: scene {i} still breaks rules after repairs ({e})") from None
        m = await visual_fit(ctx, scene, m, design.theme.style, names)
        set_photos(m, scene)
        matches.append((i, m))
        verdicts = {v.element: v for v in m.verdicts}
        for entry in log:                # retrieval learning: what was shown, what the Matcher chose
            v = verdicts.get(entry["element"])
            if v is not None:
                await learning.record_search(ctx.build_id, i, entry["element"], entry["kind"], entry["query"],
                                             entry["shown"], v.component if v.verdict in ("fits", "almost") else None,
                                             v.verdict)
        planned.update({v.brief.name: v.brief.what for v in m.verdicts if v.brief and v.brief.name not in planned})
    briefs, uses = plan_components(matches, design)
    for i, m in matches:   # each verdict remembers which component it will be built as (for the script step)
        ctx.state.scenes[i].matches = [{**v.model_dump(), **({"build": uses[(i, v.element)]} if (i, v.element) in uses else {})}
                                       for v in m.verdicts]
    ctx.state.components = {name: ComponentState(brief=b) for name, b in briefs.items()}


def set_photos(m: SceneMatch, scene: SceneDesign) -> None:
    """Code, not the model, puts each object's photo into its component's parameters."""
    photos, cat = photo_of(scene), kit.catalogue()
    for v in m.verdicts:
        c = cat.get(v.component or "")
        if v.element in photos and v.verdict == "fits" and c is not None and photo_params(c):
            v.params = {**v.params, photo_params(c)[0]: photos[v.element]}


async def visual_fit(ctx: StepContext, scene: SceneDesign, m: SceneMatch, style: str, names: list[str]) -> SceneMatch:
    """The visual fit check (M4; only with settings.visual_fit_check): each prop the Matcher says FITS is rendered
    in the test studio with the Matcher's parameters, and the vision judge compares the render with the element's
    description. "Not it" turns the verdict into "almost": a new version of that component, with a brief made by code
    from the component's own description and the judge's notes (never the design text: it may be personal)."""
    if not settings().visual_fit_check:
        return m
    import tempfile
    from types import SimpleNamespace
    from pathlib import Path
    from yaadein.builder import author, verify
    from yaadein.builder.verifier import component_test as CT
    whats = {eid: what for eid, _, what in elements(scene)}
    cat = kit.catalogue()
    for v in m.verdicts:
        c = cat.get(v.component or "")
        if v.verdict != "fits" or c is None or c.kind != "prop" or photo_params(c):   # photo props: kit-only
            continue
        with tempfile.TemporaryDirectory(prefix="yaadein-fit-") as tmp:
            script, manifest = CT.test_gift(c.ref, "prop", v.element, v.params, c.animations,
                                            list(c.footprint) if c.footprint else None, style)
            gift = CT.write_gift(Path(tmp) / "gift", script, manifest)
            rep_ = await CT.render(gift, await verify.player(), Path(tmp) / "shots", "prop", v.element, False)
            if not (rep_.before and rep_.after and rep_.before.exists() and rep_.after.exists()):
                continue
            verdict, model, tokens = await author.judge(SimpleNamespace(id=v.element, what=whats.get(v.element, "")),
                                                        style, "prop", rep_.before, rep_.after)
        if verdict is None or (verdict.looks_like_brief and verdict.score >= 3):
            harness.record("builder", "visual_fit", rule="confirmed" if verdict else "unjudged")
            continue
        notes = "; ".join(verdict.problems[:3])
        what = f"{c.description.rstrip('.')}, changed so that it fits: {notes}" if notes else c.description
        if any(n and re.search(rf"(?<!\w){re.escape(n.lower())}(?!\w)", what.lower()) for n in names):
            what = c.description                     # the judge echoed a name: keep only the component's own words
        v.verdict, v.missing = "almost", notes or "the render doesn't look like the design's element"
        v.brief = BriefDraft(name=v.element, what=what, animations=c.animations,
                             params={n: str(sp.get("description") or n) for n, sp in c.params.get("properties", {}).items()})
        harness.record("builder", "visual_fit", rule="rejected", score=verdict.score)
    return m


async def build_components(ctx: StepContext) -> None:
    """Step 2b. In M3a we build missing components by hand from their briefs (M3b: the Author). The build waits
    until every one is done; `builder.cli done` records each one, then `builder.cli resume` carries on."""
    kit.catalogue.cache_clear()
    waiting = []
    for name, c in ctx.state.components.items():
        if c.status == "done" and c.ref and c.ref not in kit.catalogue():
            c.status, c.findings = "waiting", [Issue(path=name, rule="missing_ref", message=f"{c.ref} isn't in the kit")]
        if c.status == "failed":          # left out of the gift (author.simplify): nothing to wait for
            continue
        if c.status != "done":
            c.status = "by_hand" if c.status == "waiting" else c.status
            waiting.append(name)
    if waiting:
        raise Pause(f"{len(waiting)} component(s) to build by hand: {', '.join(sorted(waiting))}")
