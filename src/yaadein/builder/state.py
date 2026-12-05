"""The build state: one per build, owned by the orchestrator, saved after every change (builds.state).

Shared fields plus a sub-state per agent role: one SceneState per scene (the Director), one ComponentState per
component to build (Authors in M3b; us, by hand, in M3a). Agents never get this object: the orchestrator builds each
agent's input from it and writes back only what code has checked (DESIGN.md §4.3.2).

The design and match payloads are plain dicts until the Director's step defines them (slice 2).
"""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

Step = Literal["design", "match", "build_components", "script", "texts", "verify", "package", "preview"]
STEPS: tuple[Step, ...] = ("design", "match", "build_components", "script", "texts", "verify", "package")
Status = Literal["running", "needs_component", "ready", "failed", "cancelled"]


class Issue(BaseModel):
    """A problem code found in a piece of work: names its rule, so it can be fed back as a precise correction."""
    path: str
    rule: str
    message: str


class Budget(BaseModel):
    """What a build may spend, and what it has spent. Over any limit, the build stops."""
    # sized for a build whose Authors make ~10 components (up to 4 attempts each, ~10K tokens an attempt) on top of
    # the Director's ~40 calls; measured on the fictional briefs, 2026-12-02 (docs/reports/2026-12-02-builder.md)
    max_calls: int = 200
    max_tokens: int = 1_000_000
    max_seconds: float = 60 * 60        # working time; time spent waiting for a component doesn't count
    calls: int = 0
    tokens: int = 0
    seconds: float = 0

    def over(self) -> str | None:
        if self.calls > self.max_calls:
            return f"model calls ({self.calls} > {self.max_calls})"
        if self.tokens > self.max_tokens:
            return f"tokens ({self.tokens} > {self.max_tokens})"
        if self.seconds > self.max_seconds:
            return f"time ({self.seconds:.0f}s > {self.max_seconds:.0f}s)"
        return None


class AgentMessage(BaseModel):
    """Agents never talk directly: typed messages go through the orchestrator, which records them here."""
    kind: Literal["clarify", "propose_alternative", "review", "request", "blocker"]
    sender: str                     # "director", "author:kolam", ...
    to: str
    about: str                      # a scene number, a component id ...
    text: str
    answer: str | None = None
    rounds: int = 1


class ComponentBrief(BaseModel):
    """What to build, with NO personal content: an Author (or we) build from this alone."""
    id: str                         # element id, e.g. "kolam"
    kind: Literal["env", "prop", "fx", "cam", "text", "transition", "music"]
    what: str                       # plain description of the thing and how it should look and behave
    params: dict[str, str] = {}     # parameter name -> what it controls
    anchors: dict[str, str] = {}    # anchors it must provide (environments) -> what each is for
    animations: list[str] = []
    sits_on: str | None = None      # props: the kind and size of anchor it sits on
    style: str = ""                 # the gift's style, e.g. low_poly
    base: str | None = None         # an existing kit component this is a new version of ("almost")
    used_in: list[int] = []         # scene numbers


class ComponentState(BaseModel):
    brief: ComponentBrief
    status: Literal["waiting", "building", "testing", "done", "failed", "by_hand"] = "waiting"
    ref: str | None = None          # gift:prop/kolam@draft1 (or a kit ref) once it exists
    attempts: int = 0
    findings: list[Issue] = []


class SceneState(BaseModel):
    index: int
    design: dict = {}               # from the design step
    matches: list[dict] = []        # each designed element: fits / almost / no
    script: dict | None = None      # this scene's part of the scene description
    repairs: int = 0
    issues: list[Issue] = []


class TextsState(BaseModel):
    manifest: dict | None = None    # {"editables": ..., "photos": ...}
    issues: list[Issue] = []
    photo_uploads: dict[str, str] = {}   # the gift's photo id ("p1") -> the sender's upload it is (builder/photos.py)


class VerifyReport(BaseModel):
    ok: bool
    findings: list[Issue] = []
    screenshots: list[str] = []     # storage keys


class BuildState(BaseModel):
    gift_id: UUID
    concept_id: int
    step: Step = "design"
    design: dict | None = None      # theme, pacing, signature moment
    budget: Budget = Field(default_factory=Budget)
    messages: list[AgentMessage] = []
    scenes: list[SceneState] = []                       # the Director's, one per scene
    components: dict[str, ComponentState] = {}          # the Authors', keyed by element id
    texts: TextsState | None = None
    report: VerifyReport | None = None
    package: str | None = None      # storage prefix of the packaged gift
