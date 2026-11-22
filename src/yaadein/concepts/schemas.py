"""What the concept models return. A Concept is also what gets frozen on accept and handed to the builder."""

from typing import Literal

from pydantic import BaseModel

Status = Literal["green", "yellow", "red"]
Structure = Literal["journey", "explore", "grows", "other"]


class Part(BaseModel):
    element: str          # what this part of the scene is, in plain words
    capability: str       # id from the capability catalogue, or "none"
    status: Status
    note: str
    alternative: str      # required for red: a feasible version that keeps the emotional core; else ""


class Scene(BaseModel):
    title: str
    what_happens: str
    interaction: str            # what the recipient does (tap, scroll, hold...) or "watch"
    uses_answers: list[int]     # answer numbers [n] from the brief this scene's content comes from
    uses_photos: list[str]      # photo labels (P1, P2 ...) shown in this scene
    text_on_screen: list[str]   # exact lines the recipient reads
    signature: bool             # the one moment the whole gift builds to
    parts: list[Part]


class Concept(BaseModel):
    title: str
    structure: Structure
    emotional_core: str
    logline: str
    art_style: str
    palette: list[str]
    music_mood: str
    scenes: list[Scene]


class Invention(BaseModel):
    scene: int            # 0-based; -1 for the concept's logline/core
    claim: str
    kind: Literal["invented", "embellished"]


class Judgement(BaseModel):
    inventions: list[Invention]


class Refinement(BaseModel):
    conflict: str         # "" if the request can be applied; else a gentle explanation for the sender
    change_summary: str   # one line for the sender: what changed
    concept: Concept      # the full updated concept (unchanged copy if there is a conflict)
