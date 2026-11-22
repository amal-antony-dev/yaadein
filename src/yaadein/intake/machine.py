"""Intake state machine: pure logic, no I/O. The code decides the moves; the model only writes the words.

Phases:   basics -> interview <-> checkpoint -> photos -> avoid -> done
Interview: a flat list of topics. Each topic = an opening question (tap options) + at most MAX_FOLLOW_UPS open
           follow-ups (never options). A tapped answer is a category, so it always gets a follow-up.
Coverage:  rich details (specific or emotional, never from a tap) in MIN_RICH_TOPICS topics, MIN_DISTINCT_SLOTS
           topics touched, and every required topic done (or skipped).
Checkpoint: once coverage is met and the model wants to leave a topic, the sender chooses "more" (EXTRA_TOPICS more
           topics) or "ideas" (end the interview).
"""

from dataclasses import asdict, dataclass, field
from typing import Literal
from uuid import uuid4

from yaadein.intake.topics import TopicSet

Phase = Literal["basics", "interview", "checkpoint", "photos", "avoid", "done"]
Move = Literal["follow_up", "new_topic", "finish"]

MAX_QUESTIONS = 14        # interview questions (the checkpoint and avoid steps don't count)
MAX_FOLLOW_UPS = 2
MIN_RICH_TOPICS = 2
MIN_DISTINCT_SLOTS = 3
EXTRA_TOPICS = 2
FORCE_REQUIRED_AFTER = 3  # after this many topics, the next new topic must be a required one


@dataclass
class Topic:
    slot: str
    follow_ups: int = 0
    closed: bool = False


@dataclass
class Pending:
    """The prompt currently waiting for the sender."""
    kind: Literal["question", "checkpoint", "avoid"]
    text: str
    options: list[str]
    slot: str
    move: str
    id: str = field(default_factory=lambda: uuid4().hex)   # answers must name the prompt they answer


@dataclass
class IntakeState:
    phase: Phase = "basics"
    topics: list[Topic] = field(default_factory=list)
    checkpoint: Literal["more", "ideas"] | None = None
    topic_limit: int | None = None
    pending: Pending | None = None

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> "IntakeState":
        if not d:
            return cls()
        return cls(phase=d["phase"], topics=[Topic(**t) for t in d["topics"]], checkpoint=d.get("checkpoint"),
                   topic_limit=d.get("topic_limit"), pending=Pending(**d["pending"]) if d.get("pending") else None)


@dataclass
class Snapshot:
    """What the machine needs to decide: state + answers + facts (loaded from the DB)."""
    state: IntakeState
    topics: TopicSet
    answers: list[dict]   # {seq, slot, move, question, answer, tapped, skipped}, interview answers only
    facts: list[dict]     # {slot, specific, emotional, answer_seq}

    @property
    def current(self) -> Topic | None:
        t = self.state.topics
        return t[-1] if t and not t[-1].closed else None

    def rich_slots(self) -> set[str]:
        return {f["slot"] for f in self.facts if f["slot"] in self.topics.slots and (f["specific"] or f["emotional"])}

    def required_left(self) -> list[str]:
        """Required topics not yet done. Skipping a required topic counts as done (we never push)."""
        left = []
        for slot in self.topics.required:
            if slot in self.rich_slots():
                continue
            asked = [a for a in self.answers if a["slot"] == slot]
            if asked and all(a["skipped"] for a in asked):
                continue
            left.append(slot)
        return left

    def base_coverage(self) -> bool:
        touched = {f["slot"] for f in self.facts if f["slot"] in self.topics.slots}
        return len(self.rich_slots()) >= MIN_RICH_TOPICS and len(touched) >= MIN_DISTINCT_SLOTS

    def coverage_ok(self) -> bool:
        return self.base_coverage() and not self.required_left()

    def unused_slots(self) -> list[str]:
        s = self.state
        if s.topic_limit is not None and len(s.topics) >= s.topic_limit:
            return []
        used = {t.slot for t in s.topics}
        unused = [slot for slot in self.topics.slots if slot not in used]
        required = [slot for slot in self.required_left() if slot in unused]
        if required and (self.base_coverage() or len(s.topics) >= FORCE_REQUIRED_AFTER):
            return required
        return unused

    def allowed_moves(self) -> list[Move]:
        s = self.state
        if s.checkpoint == "ideas" or len(self.answers) >= MAX_QUESTIONS:
            return ["finish"]
        last = self.answers[-1] if self.answers else None
        cur = self.current
        can_follow = (cur is not None and last is not None and not last["skipped"]
                      and cur.follow_ups < MAX_FOLLOW_UPS)
        if can_follow and last["tapped"]:
            return ["follow_up"]
        moves: list[Move] = (["follow_up"] if can_follow else []) + (["new_topic"] if self.unused_slots() else [])
        if self.coverage_ok() and not (s.checkpoint == "more" and moves):
            moves.append("finish")
        return moves or ["finish"]

    def checkpoint_due(self, move: Move) -> bool:
        """Offer the checkpoint once coverage is met and the model wants to leave the topic (never mid-topic)."""
        return self.state.checkpoint is None and self.coverage_ok() and move in ("new_topic", "finish")

    def apply_move(self, move: Move, slot: str) -> None:
        if move == "follow_up":
            self.current.follow_ups += 1
            return
        if self.current:
            self.current.closed = True
        if move == "new_topic":
            self.state.topics.append(Topic(slot=slot))

    def close_interview(self) -> None:
        if self.current:
            self.current.closed = True
