"""Step 1, Design (DESIGN.md §4.3): the Director designs the gift freely, with the kit hidden.

The Director turns the accepted concept into a concrete design: per scene, the setting, the objects and effects,
the camera, the one interaction, the lines and where they appear, the beat; and for the gift, the theme and pacing.
It designs against what the PLAYER can do (tap and hold, camera moves, text placements, styles), never against the
kit's components: the kit realises the idea later; it never shapes it.

Code checks the design against the concept (same scenes, the same signature moment, every on-screen line placed
word for word, one interaction per scene on something in the scene) and the player's limits; issues go back to the
Director as precise corrections (orchestrator.attempt, at most 2 repairs).
"""

import json
import re
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from yaadein.builder import director, variety
from yaadein.builder.orchestrator import BuildFailed, StepContext, StepFailed
from yaadein.builder.state import Issue, SceneState
from yaadein.concepts.brief import Brief, load_brief
from yaadein.concepts.schemas import Concept
from yaadein.core import harness, styles
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q

P = director.P
MAX_TOKENS = 6000         # the design is the Director's biggest single output
MIN_OBJECTS, MAX_OBJECTS, MAX_EFFECTS = 2, 6, 3   # per scene: enough to make a place real; light enough for phones
MAX_ENDING = 400          # the ending says what the letter should carry; the letter itself is written later
SLUG = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
HEX_ANY = re.compile(r"#[0-9a-fA-F]{6}(?![0-9a-fA-F])")


# ---- what the Director returns ------------------------------------------------------------------------------------

class Element(BaseModel):
    id: str                       # unique in the gift, lowercase_with_underscores (e.g. "murukku_packet")
    what: str                     # what it is and how it looks, concretely
    does: list[str] = []          # what it must do: "tears open when tapped", "glows brighter while held"
    photo: str | None = None      # objects only: the sender's photo it shows ("P1"); a kit photo component draws it


class Setting(BaseModel):
    id: str
    what: str                     # the place, concretely
    time_of_day: Literal["dawn", "morning", "day", "dusk", "sunset", "night"]
    details: list[str] = []       # what must be visible there: "rain on the window", "the sea far below"


class Line(BaseModel):
    text: str                     # exactly as in the concept
    where: str                    # an element id or the setting id (text on/near it), "sky", or screen_top /
                                  # screen_center / screen_bottom
    when: str                     # what makes it appear: "after the camera move", "after tapping murukku_packet", ...


class Interaction(BaseModel):
    target: str                   # the element id the recipient touches
    gesture: Literal["tap", "hold"]
    result: str                   # what happens


class SceneDesign(BaseModel):
    concept_scene: int            # 0-based index of the concept's scene
    setting: Setting
    objects: list[Element] = []
    effects: list[Element] = []   # particles, glows, weather, light changes
    camera: str                   # how the camera moves, in plain words
    interaction: Interaction
    lines: list[Line]
    beat: str                     # what the recipient should feel here
    signature: bool
    transition_out: str           # how it leaves for the next scene (or the ending)
    used_alternatives: list[str] = []   # concept parts replaced by their alternative, and why


class Theme(BaseModel):
    style: Literal["low_poly", "toon", "pastel", "watercolour", "paper_cut"]   # core/styles.py (a test keeps them equal)
    palette: list[str] = Field(min_length=3, max_length=5)    # hex colours: base first, accent, light last

    @field_validator("palette", mode="before")
    @classmethod
    def _colours(cls, v):
        """Code fixes formatting, not the model: every #rrggbb found counts (a model once glued five colours into
        one string with stray characters between them). Anything without a hex colour stays for the check."""
        if not isinstance(v, list):
            return v
        out = []
        for item in v:
            found = HEX_ANY.findall(item) if isinstance(item, str) else []
            out.extend(c.lower() for c in found) if found else out.append(item)
        return out
    lighting: Literal["warm", "cool", "dusk", "night", "morning", "neutral"]
    font: Literal["serif_soft", "sans_clean", "handwritten", "rounded"]
    music_mood: str


class GiftDesign(BaseModel):
    theme: Theme
    pacing: str
    scenes: list[SceneDesign]
    ending: str                   # what the closing letter should carry, in a sentence or two (written in the texts step)


# ---- code checks --------------------------------------------------------------------------------------------------

def _norm(s: str) -> str:
    return " ".join(s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').split()).strip()


def photo_issues(design: GiftDesign, concept: Concept, photos: set[str]) -> list[Issue]:
    """Photos: only on objects, only the sender's, at most once per scene, and every photo the concept's scene
    promises appears in that scene."""
    issues: list[Issue] = []
    add = lambda path, rule, msg: issues.append(Issue(path=path, rule=rule, message=msg))  # noqa: E731
    for i, s in enumerate(design.scenes):
        p = f"scenes[{i}]"
        for e in s.effects:
            if e.photo:
                add(f"{p}.effects.{e.id}", "photo_on_effect", f"a photo is shown by an object, not an effect: give "
                                                              f"{e.photo} to an object (a frame, a print, a card)")
        shown = [o.photo.upper() for o in s.objects if o.photo]
        for o in s.objects:
            if o.photo and o.photo.upper() not in photos:
                add(f"{p}.objects.{o.id}.photo", "unknown_photo", f"'{o.photo}' isn't one of the sender's photos "
                                                                  f"({', '.join(sorted(photos)) or 'there are none'})")
        for dup in {x for x in shown if shown.count(x) > 1}:
            add(f"{p}.objects", "photo_twice", f"{dup} is shown by two objects in this scene; show it once")
        cs = concept.scenes[i] if i < len(concept.scenes) else None
        for want in (cs.uses_photos if cs else []):
            if want.upper() in photos and want.upper() not in shown:
                add(f"{p}.objects", "photo_missing", f"the concept shows the sender's photo {want.upper()} in this "
                                                     f"scene: give it to an object here (\"photo\": \"{want.upper()}\")")
    return issues


def design_issues(design: GiftDesign, concept: Concept, photos: set[str] = frozenset()) -> list[Issue]:
    issues: list[Issue] = photo_issues(design, concept, {p.upper() for p in photos})
    add = lambda path, rule, msg: issues.append(Issue(path=path, rule=rule, message=msg))  # noqa: E731

    if len(design.scenes) != len(concept.scenes):
        add("scenes", "scene_count", f"design {len(concept.scenes)} scenes, one per concept scene (got "
                                     f"{len(design.scenes)})")
    for i, s in enumerate(design.scenes):
        if s.concept_scene != i:
            add(f"scenes[{i}].concept_scene", "scene_order", f"scene {i} must design concept scene {i}, in order")

    for c in design.theme.palette:
        if not HEX.match(c):
            add("theme.palette", "palette_hex", f"'{c}' is not a hex colour like #14213d")
    fonts = styles.STYLES[design.theme.style].fonts
    if design.theme.font not in fonts:
        add("theme.font", "font_style", f"the {design.theme.style} look goes with the fonts {', '.join(fonts)}, "
                                        f"not {design.theme.font}")

    ids: dict[str, str] = {}
    for i, s in enumerate(design.scenes):
        p = f"scenes[{i}]"
        cs = concept.scenes[i] if i < len(concept.scenes) else None
        here = {s.setting.id, *(o.id for o in s.objects), *(e.id for e in s.effects)}
        for kind, el_id in [("setting", s.setting.id), *[("object", o.id) for o in s.objects],
                            *[("effect", e.id) for e in s.effects]]:
            if not SLUG.match(el_id):
                add(f"{p}.{kind}", "element_id", f"'{el_id}' must be lowercase_with_underscores")
            elif el_id in ids and kind != "setting":
                add(f"{p}.{kind}", "duplicate_id", f"'{el_id}' is already used ({ids[el_id]}); give each element "
                                                   f"its own id, or reuse the same setting id only for the same place")
            ids.setdefault(el_id, p)
        for kind, el in [("setting", s.setting), *[("objects", o) for o in s.objects], *[("effects", e) for e in s.effects]]:
            if len(el.what.split()) < 4:
                add(f"{p}.{kind}.{el.id}", "vague", f"describe '{el.id}' in a full phrase a builder can make "
                                                    f"(what it is, how it looks), not '{el.what}'")
        if len(s.objects) < MIN_OBJECTS:
            add(f"{p}.objects", "too_few_objects", f"give the scene at least {MIN_OBJECTS} objects: the one the "
                                                   f"recipient touches and what makes the place feel real")
        if len(s.objects) > MAX_OBJECTS:
            add(f"{p}.objects", "too_many_objects", f"at most {MAX_OBJECTS} objects per scene (phones)")
        if len(s.effects) > MAX_EFFECTS:
            add(f"{p}.effects", "too_many_effects", f"at most {MAX_EFFECTS} effects per scene (phones)")
        if s.interaction.target not in {o.id for o in s.objects}:
            add(f"{p}.interaction.target", "interaction_target",
                f"'{s.interaction.target}' must be one of this scene's objects: {sorted(o.id for o in s.objects)}")
        for j, line in enumerate(s.lines):
            if line.where not in here | {"sky", "screen_top", "screen_center", "screen_bottom"}:
                add(f"{p}.lines[{j}].where", "line_place", f"'{line.where}' must be an element of this scene, "
                                                           f"sky, screen_top, screen_center or screen_bottom")
        if cs is None:
            continue
        if s.signature != cs.signature:
            add(f"{p}.signature", "signature", "the signature moment must stay where the concept puts it "
                                               f"(concept scene {i} signature = {cs.signature})")
        wanted = [_norm(t) for t in cs.text_on_screen]
        got = [_norm(line.text) for line in s.lines]
        for t in wanted:
            if t not in got:
                add(f"{p}.lines", "line_missing", f"the concept's line must appear word for word: \"{t}\"")
        for t in got:
            if t not in wanted:
                add(f"{p}.lines", "line_invented", f"\"{t}\" is not one of this scene's concept lines; on-screen "
                                                   f"lines come from the concept only")
    if len(design.ending) > MAX_ENDING:
        add("ending", "ending_too_long", f"in at most {MAX_ENDING} characters, say what the letter should carry; "
                                         f"don't write the letter (that comes later)")
    if sum(s.signature for s in design.scenes) != 1:
        add("scenes", "signature", "exactly one scene is the signature moment")
    return issues


# ---- the step -----------------------------------------------------------------------------------------------------

def prompt(brief: Brief, concept: Concept, target: str, vibe: str | None,
           recent: list[variety.Look] | None = None) -> tuple[str, str]:
    system = P.render("design_system", photos=P.render("photos_some" if brief.photos else "photos_none"),
                      styles=styles.menu())
    user = P.render("design_user", brief=brief.text, concept=json.dumps(concept.model_dump(), ensure_ascii=False, indent=1),
                    target="phones and laptops" if target == "both" else "laptops only",
                    vibe=vibe or "let the memories decide", scenes=len(concept.scenes),
                    variety=variety.describe(recent or []).replace("\n", "\n  "))
    return system, user


async def design_gift(ctx: StepContext, brief: Brief, concept: Concept, target: str, vibe: str | None,
                      recent: list[variety.Look] | None = None) -> GiftDesign:
    """The Director's design, checked and repaired; the fallback model gets a turn if the first can't get it right.
    A look that repeats recent gifts is pointed out once (variety.py); a second time it stands."""
    system, user = prompt(brief, concept, target, vibe, recent)
    stage = {"look": "unasked"}           # unasked -> asked -> settled

    def check(d: GiftDesign) -> list[Issue]:
        found = design_issues(d, concept, set(brief.photos))
        repeated = variety.look_issues(d.theme.style, d.theme.lighting, d.theme.palette, recent or [])
        if stage["look"] == "unasked" and repeated:
            stage["look"] = "asked"
            harness.record("builder", "look_repeated", rule="asked")
            found += repeated
        elif stage["look"] == "asked":
            stage["look"] = "settled"
            harness.record("builder", "look_repeated", rule="kept" if repeated else "changed")
        return found
    try:
        return await director.ask(ctx, "design", "", system, user, GiftDesign, check, MAX_TOKENS, temperature=0.8)
    except StepFailed as e:
        raise BuildFailed(f"design: no valid design after repairs ({e})") from None


async def step(ctx: StepContext) -> None:
    async with db.acquire() as conn:
        row = await conn.fetchrow(Q.get_concept, ctx.state.concept_id, ctx.state.gift_id)
        gift = await conn.fetchrow(Q.load_gift, ctx.state.gift_id)
        brief = await load_brief(conn, ctx.state.gift_id)
    if row is None:
        raise BuildFailed("design: the accepted concept is gone")
    try:
        concept = Concept.model_validate(row["data"])
    except ValidationError as e:   # retrying can't fix stored data: fail clearly at once
        raise BuildFailed(f"design: the accepted concept doesn't match its schema ({e.error_count()} errors)") from None
    machine = gift["concepts_machine"] or {}
    design = await design_gift(ctx, brief, concept, machine.get("target") or "both", machine.get("vibe"),
                               await variety.recent_looks(ctx.state.gift_id))
    ctx.state.design = design.model_dump(exclude={"scenes"})
    ctx.state.scenes = [SceneState(index=i, design=s.model_dump()) for i, s in enumerate(design.scenes)]
