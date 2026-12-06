"""The scene description ("script") and the manifest: the contract between the Director, the player and the
validator (DESIGN.md §3.3, §4.3).

The script composes kit components by id (`kit:env/train_interior@2`, or `gift:...@draftN` for a gift's own new
components), places props on named anchors, and runs a small timeline of cues per scene. Texts appear only as
references to editables; the words live in the manifest. No personal content in the script.
"""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

COMPONENT_REF = re.compile(r"^(kit|gift):(env|prop|fx|cam|text|transition|music)/[a-z0-9_]+@([0-9]+|draft[0-9]+)$")
SLUG = re.compile(r"^[a-z][a-z0-9_]*$")
EDITABLE_ID = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$")
# when a cue fires: at the start, N seconds after the start, after the scene's camera move or an effect, on a tap or hold
TRIGGER = re.compile(r"^(start|start\+\d+(\.\d+)?s|camera_done|effect_done|tap:[a-z][a-z0-9_]*|hold:[a-z][a-z0-9_]*)$")
SCREEN_ANCHORS = {"screen.top", "screen.center", "screen.bottom"}
MAX_OFFSET = 0.15   # metres a prop may be nudged from its anchor


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


def _ref(v: str) -> str:
    if not COMPONENT_REF.match(v):
        raise ValueError(f"'{v}' is not a component reference like kit:env/name@1")
    return v


class ComponentUse(Strict):
    use: str
    params: dict = Field(default_factory=dict)

    @field_validator("use")
    @classmethod
    def _component(cls, v):
        return _ref(v)


class Prop(ComponentUse):
    id: str
    at: str                                   # an anchor of the scene's environment
    offset: tuple[float, float, float] | None = None

    @field_validator("id")
    @classmethod
    def _slug(cls, v):
        if not SLUG.match(v):
            raise ValueError("prop ids are lowercase words with underscores")
        return v

    @field_validator("offset")
    @classmethod
    def _small(cls, v):
        if v and max(abs(x) for x in v) > MAX_OFFSET:
            raise ValueError(f"offset is capped at {MAX_OFFSET} m per axis; use another anchor instead")
        return v


class Effect(ComponentUse):
    id: str | None = None
    at: str | None = None                     # optional anchor; scene-wide if omitted


Action = Literal["camera", "show", "hint", "play", "effect", "sound", "allow_continue"]


class Cue(Strict):
    at: str
    do: Action
    use: str | None = None                    # camera path / effect / sound component
    from_: str | None = Field(default=None, alias="from")
    to: str | None = None
    around: str | None = None
    seconds: float | None = Field(default=None, gt=0, le=30)
    degrees: float | None = None
    text: str | None = None                   # editable id
    style: str | None = None                  # text style component
    on: str | None = None                     # anchor (scene or screen.*) where text appears
    target: str | None = None                 # prop or effect id
    animation: str | None = None
    label: str | None = None                  # hint label: tap | hold
    params: dict = Field(default_factory=dict)

    @field_validator("at")
    @classmethod
    def _trigger(cls, v):
        if not TRIGGER.match(v):
            raise ValueError(f"'{v}' isn't a trigger (start, start+2s, camera_done, effect_done, tap:<prop>, hold:<prop>)")
        return v

    @field_validator("use", "style")
    @classmethod
    def _component(cls, v):
        return _ref(v) if v is not None else v


class Scene(Strict):
    id: str
    title: str = ""
    signature: bool = False
    environment: ComponentUse
    props: list[Prop] = Field(default_factory=list)
    effects: list[Effect] = Field(default_factory=list)
    timeline: list[Cue]
    next: ComponentUse | None = None


class Music(ComponentUse):
    volume: float = Field(default=0.6, ge=0, le=1)


class Theme(Strict):
    palette: list[str] = Field(min_length=2, max_length=6)
    lighting: Literal["warm", "cool", "dusk", "night", "morning", "neutral"]
    style: str                                # one of core/styles.py; components must support it
    font: Literal["serif_soft", "sans_clean", "handwritten", "rounded"]
    music: Music | None = None

    @field_validator("style")
    @classmethod
    def _style(cls, v):
        from yaadein.core.styles import NAMES
        if v not in NAMES:
            raise ValueError(f"style must be one of {', '.join(NAMES)}")
        return v

    @field_validator("palette")
    @classmethod
    def _hex(cls, v):
        bad = [c for c in v if not re.match(r"^#[0-9a-fA-F]{6}$", c)]
        if bad:
            raise ValueError(f"palette colours must be #rrggbb: {bad}")
        return v


class Ending(Strict):
    text: str                                 # editable id (the letter / main message)
    style: str
    then: str | None = None                   # editable id (the sign-off)


class Script(Strict):
    format: Literal[1] = 1
    player: str
    target: Literal["both", "desktop"]
    theme: Theme
    flow: Literal["tap_to_continue"] = "tap_to_continue"
    scenes: list[Scene] = Field(min_length=1, max_length=8)
    ending: Ending | None = None


# ---------- manifest ----------

class Editable(Strict):
    value: str
    kind: Literal["short-text", "long-text"] = "short-text"
    max_chars: int = Field(gt=0, le=2000)
    max_lines: int | None = Field(default=None, gt=0)
    source: str                               # answer:<seq> | concept | drafted | caption


PHOTO_ID = re.compile(r"^p[0-9]{1,2}$")       # p1, p2 ... (the brief's P1, P2 in lower case)
PHOTO_FILE = re.compile(r"^media/p[0-9]{1,2}\.jpg$")


class Photo(Strict):
    """One of the sender's photos in the gift: the file (in the gift's media/ folder), its size, and the editable
    holding its caption (if the sender wrote one). Photo components get the id as their "photo" parameter."""
    file: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    caption: str | None = None                # editable id, e.g. "photos.p1"

    @field_validator("file")
    @classmethod
    def _file(cls, v):
        if not PHOTO_FILE.match(v):
            raise ValueError("photo files are media/p<n>.jpg")
        return v


class Manifest(Strict):
    editables: dict[str, Editable]
    photos: dict[str, Photo] = Field(default_factory=dict)

    @field_validator("editables")
    @classmethod
    def _ids(cls, v):
        bad = [k for k in v if not EDITABLE_ID.match(k)]
        if bad:
            raise ValueError(f"editable ids look like scene.line1: {bad}")
        return v

    @field_validator("photos")
    @classmethod
    def _photo_ids(cls, v):
        bad = [k for k in v if not PHOTO_ID.match(k)]
        if bad:
            raise ValueError(f"photo ids look like p1: {bad}")
        return v


def photo_params(c: "KitComponent") -> list[str]:
    """The parameters of a component that take one of the gift's photos: "photo", "photo_2" ..."""
    return [n for n in c.params.get("properties", {}) if n == "photo" or n.startswith("photo_")]


# ---------- kit component metadata (library/kit/<kind>/<name>/<version>/component.json) ----------

class Anchor(Strict):
    kind: Literal["surface", "point", "viewpoint"]
    size: tuple[float, float] | None = None   # surfaces: usable width x depth in metres
    holds: int = 1                            # surfaces: how many props


class KitComponent(Strict):
    id: str                                   # kit:env/train_interior (no version)
    version: int | str
    kind: Literal["env", "prop", "fx", "cam", "text", "transition", "music"]
    description: str
    params: dict = Field(default_factory=lambda: {"type": "object", "properties": {}, "additionalProperties": False})
    anchors: dict[str, Anchor] = Field(default_factory=dict)
    footprint: tuple[float, float] | None = None   # props: width x depth in metres
    animations: list[str] = Field(default_factory=list)
    styles: list[str] = Field(default_factory=list)  # empty = works with any style
    shows: list[str] = Field(default_factory=list)   # environments: what the place visibly contains (for matching)
    status: Literal["draft", "candidate", "stable", "deprecated"] = "stable"

    @property
    def ref(self) -> str:
        return f"{self.id}@{self.version}"
