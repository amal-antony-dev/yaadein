"""The interviewer model call: given the snapshot, write the next question and extract facts from the last answer.

The machine says which moves are allowed; we validate the model's choice and the question's wording and
regenerate (up to MAX_ATTEMPTS) with a correction when it breaks a rule.
"""

import json
import logging
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from yaadein.core import harness, llm
from yaadein.core.config import settings
from yaadein.core.prompts import load_prompts
from yaadein.intake.checks import question_problem
from yaadein.intake.machine import MAX_FOLLOW_UPS, Snapshot
from yaadein.intake.texts import texts

log = logging.getLogger(__name__)
P = load_prompts(Path(__file__).parent / "prompts" / "interviewer.yaml")
MAX_ATTEMPTS = 3


class TurnFact(BaseModel):
    slot: str
    label: str
    specific: bool
    emotional: bool


class Turn(BaseModel):
    facts: list[TurnFact]            # from the LAST answer only
    move: Literal["follow_up", "new_topic", "finish"]
    target_slot: str
    question: str
    options: list[str]
    reason: str


def system_prompt(basics: dict, snap: Snapshot) -> str:
    return P.render(
        "system", occasion=basics["occasion"], relationship=basics["relationship"], language=basics["language"],
        slots=json.dumps(snap.topics.slots, indent=1, ensure_ascii=False), example=texts(basics["language"])["example"])


def model_input(basics: dict, snap: Snapshot) -> str:
    cur = snap.current
    return json.dumps({
        "basics": basics,
        "conversation": [{"q": a["question"], "topic": a["slot"],
                          "answer": "(skipped)" if a["skipped"] else a["answer"],
                          "answered_by": "tap" if a["tapped"] else "typed"} for a in snap.answers],
        "current_topic": cur.slot if cur else None,
        "follow_ups_left_on_current_topic": (MAX_FOLLOW_UPS - cur.follow_ups) if cur else 0,
        "unused_slots": snap.unused_slots(),
        "required_topics_left": snap.required_left(),
        "allowed_moves": snap.allowed_moves(),
    }, ensure_ascii=False)


def turn_problem(turn: Turn, snap: Snapshot) -> tuple[str, str] | None:
    """Return (rule name, correction for the model), or None if the turn follows the rules."""
    allowed = snap.allowed_moves()
    if turn.move not in allowed:
        return "move_not_allowed", P.render("move_not_allowed", move=turn.move, allowed=allowed)
    if turn.move == "new_topic" and turn.target_slot not in snap.unused_slots():
        return "slot_not_unused", P.render("slot_not_unused", unused=snap.unused_slots())
    if turn.move == "finish":
        return None  # a closing line, not a question
    return question_problem(P, turn.question, [a["question"] for a in snap.answers])


async def next_turn(basics: dict, snap: Snapshot) -> Turn:
    model = settings().gemini_model
    system = system_prompt(basics, snap)
    messages = [{"role": "user", "content": model_input(basics, snap)}]
    turn: Turn | None = None
    attempts = 0
    for attempt in range(MAX_ATTEMPTS):
        attempts = attempt + 1
        result = await llm.complete_json(model, system, messages, Turn)
        try:
            candidate = Turn.model_validate_json(result.raw)
            problem = turn_problem(candidate, snap)
        except ValidationError as e:
            candidate, problem = None, ("invalid_json", P.render("invalid_json", error=e))
        if candidate is not None and (turn is None or problem is None):
            turn = candidate   # keep the latest valid-JSON turn as a fallback
        if problem is None:
            break
        rule, correction = problem
        harness.record("intake", "regenerate", rule=rule, model=model, attempt=attempts)
        log.info("regenerating interviewer turn (attempt %d): %s", attempts, correction)
        messages += [{"role": "assistant", "content": result.raw},
                     {"role": "user", "content": P.render("reply_again", problem=correction)}]
    if turn is None:
        harness.record("intake", "turn_failed", rule="invalid_json", model=model, attempts=attempts)
        raise llm.LLMError("interviewer never returned valid JSON")
    if turn.move not in snap.allowed_moves():   # still breaking the move rule after retries: force a safe move
        harness.record("intake", "forced_move", rule="move_not_allowed", model=model,
                       wanted=turn.move, forced=snap.allowed_moves()[0])
        turn.move = snap.allowed_moves()[0]
        if turn.move == "new_topic" and turn.target_slot not in snap.unused_slots():
            turn.target_slot = snap.unused_slots()[0]
    if turn.move == "follow_up":
        turn.options = []
        turn.target_slot = snap.current.slot
    harness.record("intake", "turn", rule=turn.move, model=model, attempts=attempts,
                   slot=turn.target_slot, facts=len(turn.facts))
    return turn
