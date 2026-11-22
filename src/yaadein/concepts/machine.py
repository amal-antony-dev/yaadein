"""Concept stage state: pure data + limits. Transitions live in service.py (quick, in the API) and worker.py (slow).

Phases:  target -> vibe -> generating -> presenting -> refining -> accepted
         presenting --"show me different ideas"--> generating (new round, up to MAX_ROUNDS)
         refining: each tweak runs as a job (working=True until it lands); revert/accept only when not working
"""

from dataclasses import asdict, dataclass
from typing import Literal

Phase = Literal["target", "vibe", "generating", "presenting", "refining", "accepted"]
MAX_ROUNDS = 3          # the first set of ideas + 2 x "show me different ideas"
MAX_REFINEMENTS = 10


@dataclass
class ConceptState:
    phase: Phase = "target"
    target: str | None = None           # both | desktop
    vibe: str | None = None             # None = let the memories decide
    round: int = 0
    chosen_id: int | None = None        # the version currently being refined
    refinements: int = 0
    working: bool = False               # a refine job is running
    request: str | None = None          # the sender's tweak waiting for the refine job (kept out of the job payload)
    prompt_id: str | None = None        # the target/vibe question currently shown

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> "ConceptState":
        return cls(**d) if d else cls()
