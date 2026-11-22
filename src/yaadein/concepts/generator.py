"""Concept generation and refinement: model calls + code checks + the faithfulness judge + one repair round.

Runs in the concept worker (background), never in a web request.
"""

import asyncio
import logging
from dataclasses import dataclass, field, replace
from pathlib import Path

from pydantic import ValidationError

from yaadein.concepts import catalogue
from yaadein.concepts.brief import Brief
from yaadein.concepts.checks import concept_issues
from yaadein.concepts.schemas import Concept, Invention, Judgement, Refinement
from yaadein.core import llm
from yaadein.core.config import settings
from yaadein.core.prompts import load_prompts

log = logging.getLogger(__name__)
P = load_prompts(Path(__file__).parent / "prompts" / "concepts.yaml")
STRUCTURES = ("journey", "explore", "grows")
WAIT = 120.0   # background work can wait longer for a rate-limit slot than a web request


@dataclass
class Checked:
    concept: Concept
    issues: list[str] = field(default_factory=list)
    inventions: list[Invention] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not self.issues and not self.inventions

    def checks_json(self) -> dict:
        return {"issues": self.issues, "inventions": [i.model_dump() for i in self.inventions]}


def _target_help(target: str) -> str:
    return P.render("target_desktop" if target == "desktop" else "target_both")


def _model() -> str:
    return settings().concept_model


async def _call(system: str, messages: list[dict], schema, temperature: float):
    result = await llm.complete_json(_model(), system, messages, schema, temperature=temperature, max_wait=WAIT)
    return schema.model_validate_json(result.raw), result.raw


async def judge(brief: Brief, concept: Concept) -> list[Invention]:
    j, _ = await _call(P.render("judge"), [{"role": "user", "content": P.render(
        "judge_input", brief=brief.text, concept=concept.model_dump_json(indent=1))}], Judgement, 0.0)
    return j.inventions


async def check(brief: Brief, concept: Concept, target: str) -> Checked:
    return Checked(concept=concept, issues=concept_issues(concept, brief, target),
                   inventions=await judge(brief, concept))


def _fix_message(c: Checked) -> str:
    lines = [P.render("fix_issue", issue=i) for i in c.issues]
    lines += [P.render("fix_invention", scene=i.scene + 1, claim=i.claim, kind=i.kind) for i in c.inventions]
    return P.render("fix", problems="\n".join(lines))


async def generate_one(brief: Brief, structure: str, target: str, vibe: str | None) -> Checked:
    """One concept of the given structure, checked; repaired once if the checks or the judge find problems."""
    system = P.render("generator", structure=structure, structure_help=P.render(f"structure_{structure}"),
                      vibe=vibe or P.render("vibe_auto"), language=brief.basics["language"],
                      target_help=_target_help(target), catalogue=catalogue.for_prompt(target))
    messages = [{"role": "user", "content": brief.text}]
    try:
        concept, raw = await _call(system, messages, Concept, 0.9)
    except ValidationError as e:
        raise llm.LLMError(f"generator returned invalid JSON: {e}") from e
    concept.structure = structure
    checked = await check(brief, concept, target)
    if checked.clean:
        return checked
    log.info("repairing %s concept: %d issues, %d inventions", structure, len(checked.issues), len(checked.inventions))
    messages += [{"role": "assistant", "content": raw}, {"role": "user", "content": _fix_message(checked)}]
    try:
        repaired, _ = await _call(system, messages, Concept, 0.5)
    except (ValidationError, llm.LLMError):
        log.warning("repair failed; keeping the first version with its findings")
        return checked
    repaired.structure = structure
    return await check(brief, repaired, target)   # keep the findings visible even if some remain


async def generate_round(brief: Brief, target: str, vibe: str | None, slots: list[int]):
    """Generate the given slots in parallel. Yields (slot, Checked | Exception) as each finishes."""
    async def one(slot: int):
        try:
            return slot, await generate_one(brief, STRUCTURES[slot], target, vibe)
        except Exception as e:   # one failed concept shouldn't sink the others
            log.exception("concept slot %d failed", slot)
            return slot, e

    for next_done in asyncio.as_completed([one(s) for s in slots]):
        yield await next_done


async def refine(brief: Brief, concept: Concept, request: str, target: str,
                 earlier_requests: list[str] = ()) -> tuple[Refinement, Checked | None]:
    """Apply the sender's request. Returns the model's refinement and, unless it's a conflict, the checked result.

    What the sender says while refining is their own words too: new memories in it are facts, not inventions. So the
    requests are added to the brief for both the refiner and the judge."""
    said = [*earlier_requests, request]
    brief = replace(brief, text=brief.text + "\n\n" + P.render("refine_said", lines="\n".join(f"- {r}" for r in said)))
    system = P.render("refiner", language=brief.basics["language"], target_help=_target_help(target),
                      catalogue=catalogue.for_prompt(target))
    messages = [{"role": "user", "content": P.render("refine_input", brief=brief.text,
                                                     concept=concept.model_dump_json(indent=1), request=request)}]
    try:
        ref, raw = await _call(system, messages, Refinement, 0.7)
    except ValidationError as e:
        raise llm.LLMError(f"refiner returned invalid JSON: {e}") from e
    if ref.conflict.strip():
        return ref, None
    ref.concept.structure = concept.structure
    checked = await check(brief, ref.concept, target)
    if not checked.clean:
        messages += [{"role": "assistant", "content": raw}, {"role": "user", "content": _fix_message(checked)}]
        try:
            fixed, _ = await _call(system, messages, Refinement, 0.5)
            if not fixed.conflict.strip():
                fixed.concept.structure = concept.structure
                ref, checked = fixed, await check(brief, fixed.concept, target)
        except (ValidationError, llm.LLMError):
            log.warning("refinement repair failed; keeping the first result with its findings")
    return ref, checked
