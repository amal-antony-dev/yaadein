"""Concept generation and refinement: model calls + code checks + the faithfulness judge + one repair round.

Runs in the concept worker (background), never in a web request.
"""

import asyncio
import logging
from dataclasses import dataclass, field, replace
from pathlib import Path

from typing import Literal

from pydantic import BaseModel, ValidationError

from yaadein.concepts import catalogue
from yaadein.concepts.brief import Brief
from yaadein.concepts.checks import concept_issues
from yaadein.concepts.schemas import Concept, Invention, Judgement, Refinement
from yaadein.core import harness, llm
from yaadein.core.config import settings
from yaadein.core.prompts import load_prompts

log = logging.getLogger(__name__)
P = load_prompts(Path(__file__).parent / "prompts" / "concepts.yaml")
STRUCTURES = ("journey", "explore", "grows")
WAIT = 180.0   # background work can wait longer for rate-limit room than a web request
# output caps per call (include hidden reasoning); they bound tokens per call on free tiers
MAX_TOKENS = {"concept": 3500, "judge": 1500, "planner": 1000, "refine": 4000}


@dataclass
class Checked:
    concept: Concept
    issues: list[str] = field(default_factory=list)
    inventions: list[Invention] = field(default_factory=list)
    judged: bool = True   # False if the faithfulness judge couldn't run

    @property
    def clean(self) -> bool:
        return not self.issues and not self.inventions

    def checks_json(self) -> dict:
        return {"issues": self.issues, "inventions": [i.model_dump() for i in self.inventions], "judged": self.judged}


def _target_help(target: str) -> str:
    return P.render("target_desktop" if target == "desktop" else "target_both")


def _model() -> str:
    return settings().concept_model


def _judge_model() -> str:
    return settings().judge_model or settings().concept_model


def _planner_model() -> str:
    return settings().planner_model or settings().concept_model


async def _call(system: str, messages: list[dict], schema, temperature: float, model: str | None = None,
                role: str = "concept"):
    """One call, validated. If the JSON doesn't match the schema (some providers don't enforce it), the exact
    validation errors go back to the model once for a corrected reply. Raises ValidationError if it still fails."""
    model = model or _model()
    for attempt in range(2):
        result = await llm.complete_json(model, system, messages, schema, temperature=temperature,
                                         max_wait=WAIT, max_tokens=MAX_TOKENS[role])
        try:
            return schema.model_validate_json(result.raw), result.raw
        except ValidationError as e:
            harness.record("concepts", "schema_fix", rule=role, model=model, errors=e.error_count(),
                           retry=attempt == 0)
            if attempt == 1:
                raise
            log.info("%s reply failed validation (%d errors); asking for a corrected reply", role, e.error_count())
            messages = [*messages, {"role": "assistant", "content": result.raw},
                        {"role": "user", "content": P.render("schema_fix", errors=_short_errors(e))}]


def _short_errors(e: ValidationError) -> str:
    return "\n".join(f"- {'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in e.errors()[:20])


def judge_view(c: Concept) -> str:
    """Only what the judge needs: the words the recipient reads and what happens (no feasibility parts, palette ...).
    Scenes are numbered from 0 to match Invention.scene."""
    lines = [f"Title: {c.title}", f"Logline: {c.logline}", f"Emotional core: {c.emotional_core}"]
    for i, s in enumerate(c.scenes):
        lines.append(f"Scene {i}: {s.title}. {s.what_happens}")
        lines += [f"  text: \"{t}\"" for t in s.text_on_screen]
    return "\n".join(lines)


async def judge(brief: Brief, concept: Concept, model: str | None = None) -> list[Invention]:
    j, _ = await _call(P.render("judge"), [{"role": "user", "content": P.render(
        "judge_input", brief=brief.text, concept=judge_view(concept))}], Judgement, 0.0,
        model=model or _judge_model(), role="judge")
    return j.inventions


async def check(brief: Brief, concept: Concept, target: str, signature: int | None = None,
                judge_model: str | None = None) -> Checked:
    issues = concept_issues(concept, brief, target)
    if signature is not None and not any(s.signature and signature in s.uses_answers for s in concept.scenes):
        issues.append(f"the signature scene must be built on answer [{signature}] as planned")
    try:
        inventions, judged = await judge(brief, concept, judge_model), True
    except llm.LLMError as e:   # a failed check mustn't throw away a good concept: keep it, marked unchecked
        harness.record("concepts", "judge_failed", model=judge_model or _judge_model())
        log.warning("faithfulness judge failed; concept kept unchecked: %s", e)
        inventions, judged = [], False
    return Checked(concept=concept, issues=issues, inventions=inventions, judged=judged)


ISSUE_RULES = (   # issue text -> rule name, for counting (checks.py and check() write these texts)
    ("signature moments", "signature_count"), ("scenes;", "scene_count"), ("cites answers", "bad_answer_ref"),
    ("uses none", "no_memory"), ("only on tapped", "tapped_only"), ("uses photos", "bad_photo_ref"),
    ("unknown capability", "unknown_capability"), ("rated", "rating_too_green"),
    ("has no alternative", "red_without_alternative"), ("as planned", "off_plan_signature"))


def issue_rule(text: str) -> str:
    return next((rule for key, rule in ISSUE_RULES if key in text), "other")


def _record_findings(c: Checked, structure: str, phase: str) -> None:
    for issue in c.issues:
        harness.record("concepts", "issue", rule=issue_rule(issue), structure=structure, phase=phase)
    for inv in c.inventions:
        harness.record("concepts", "invention", rule=inv.kind, structure=structure, phase=phase)


def _fix_message(c: Checked) -> str:
    lines = [P.render("fix_issue", issue=i) for i in c.issues]
    lines += [P.render("fix_invention", scene=i.scene + 1, claim=i.claim, kind=i.kind) for i in c.inventions]
    return P.render("fix", problems="\n".join(lines))


async def generate_one(brief: Brief, structure: str, target: str, vibe: str | None, guidance: str = "",
                       signature: int | None = None, judge_model: str | None = None) -> Checked:
    """One concept of the given structure, checked; repaired once if the checks or the judge find problems.

    guidance: extra direction from the strategy (what the other concepts do, or this concept's plan).
    signature: if planned, the answer the signature scene must be built on (checked in code)."""
    system = P.render("generator", structure=structure, structure_help=P.render(f"structure_{structure}"),
                      vibe=vibe or P.render("vibe_auto"), language=brief.basics["language"],
                      target_help=_target_help(target), catalogue=catalogue.for_prompt(target),
                      guidance=guidance or P.render("guidance_none"))
    messages = [{"role": "user", "content": brief.text}]
    try:
        concept, raw = await _call(system, messages, Concept, 0.9)
    except ValidationError as e:
        raise llm.LLMError(f"generator returned invalid JSON: {e}") from e
    concept.structure = structure
    checked = await check(brief, concept, target, signature, judge_model)
    _record_findings(checked, structure, "first")
    if checked.clean:
        _record_concept(checked, structure, repaired=False)
        return checked
    log.info("repairing %s concept: %d issues, %d inventions", structure, len(checked.issues), len(checked.inventions))
    messages += [{"role": "assistant", "content": raw}, {"role": "user", "content": _fix_message(checked)}]
    try:
        repaired, _ = await _call(system, messages, Concept, 0.5)
    except (ValidationError, llm.LLMError):
        log.warning("repair failed; keeping the first version with its findings")
        harness.record("concepts", "repair_failed", structure=structure)
        _record_concept(checked, structure, repaired=False)
        return checked
    repaired.structure = structure
    final = await check(brief, repaired, target, signature, judge_model)   # findings stay visible if some remain
    _record_findings(final, structure, "after_repair")
    _record_concept(final, structure, repaired=True)
    return final


def _record_concept(c: Checked, structure: str, repaired: bool) -> None:
    harness.record("concepts", "concept", rule=structure, model=_model(), repaired=repaired, judged=c.judged,
                   clean=c.clean, issues=len(c.issues), inventions=len(c.inventions), scenes=len(c.concept.scenes))


# ---------- strategies for a round of 3 different concepts ----------
#   parallel:   3 independent calls at once (fast; nothing stops them picking the same memories and peak)
#   sequential: one after another, each told what the earlier ones did (varied; ~3x slower; no streaming overlap)
#   plan:       a quick planner call gives each structure its own peak memory and lead memories,
#               then 3 calls run in parallel following their plan (varied and fast; one extra call)

class PlannedConcept(BaseModel):
    structure: Literal["journey", "explore", "grows"]
    signature_answer: int
    lead_answers: list[int]
    angle: str


class Plan(BaseModel):
    concepts: list[PlannedConcept]


def _summary(c: Concept) -> str:
    peak = next((s for s in c.scenes if s.signature), None)
    used = sorted({n for s in c.scenes for n in s.uses_answers})
    return P.render("summary", structure=c.structure, title=c.title, logline=c.logline,
                    peak=f"{peak.title} (answers {peak.uses_answers})" if peak else "none", used=used)


def plan_problems(plan: Plan, brief: Brief, slots: list[int]) -> list[str]:
    problems = []
    by_structure = {p.structure: p for p in plan.concepts}
    for slot in slots:
        p = by_structure.get(STRUCTURES[slot])
        if p is None:
            problems.append(f"missing a plan for {STRUCTURES[slot]}")
            continue
        if p.signature_answer not in brief.usable or p.signature_answer in brief.tapped:
            problems.append(f"{p.structure}: signature_answer [{p.signature_answer}] isn't a usable, typed answer")
        bad = [n for n in p.lead_answers if n not in brief.usable]
        if bad:
            problems.append(f"{p.structure}: lead_answers {bad} don't exist")
    peaks = [p.signature_answer for p in plan.concepts if p.structure in {STRUCTURES[s] for s in slots}]
    if len(set(peaks)) < min(len(peaks), len(_peak_candidates(brief))):
        problems.append("two concepts share a signature_answer although enough different memories exist")
    return problems


def _peak_candidates(brief: Brief) -> list[int]:
    """Answers that can carry a peak: rich ones first, then any typed answer."""
    typed = sorted(brief.usable - brief.tapped)
    return [n for n in typed if n in brief.rich] or typed or sorted(brief.usable)


def fallback_plan(brief: Brief, slots: list[int]) -> Plan:
    """Code-only plan if the planner fails: give each structure a different peak where possible."""
    peaks = _peak_candidates(brief)
    concepts = []
    for i, slot in enumerate(slots):
        peak = peaks[i % len(peaks)]
        concepts.append(PlannedConcept(structure=STRUCTURES[slot], signature_answer=peak,
                                       lead_answers=[n for n in peaks if n != peak][:3], angle=""))
    return Plan(concepts=concepts)


async def make_plan(brief: Brief, target: str, vibe: str | None, slots: list[int]) -> Plan:
    system = P.render("planner", vibe=vibe or P.render("vibe_auto"), target_help=_target_help(target),
                      structures="\n".join(f"- {P.render(f'structure_{STRUCTURES[s]}')}" for s in slots))
    messages = [{"role": "user", "content": brief.text}]
    try:
        plan, raw = await _call(system, messages, Plan, 0.7, model=_planner_model(), role="planner")
        problems = plan_problems(plan, brief, slots)
        if problems:
            messages += [{"role": "assistant", "content": raw},
                         {"role": "user", "content": P.render("plan_fix", problems="\n".join(f"- {p}" for p in problems))}]
            plan, _ = await _call(system, messages, Plan, 0.5, model=_planner_model(), role="planner")
            if plan_problems(plan, brief, slots):
                raise ValueError("plan still invalid")
        return plan
    except (ValidationError, ValueError, llm.LLMError) as e:
        harness.record("concepts", "planner_fallback", rule=type(e).__name__, model=_planner_model())
        log.warning("planner failed (%s); using the code fallback plan", e)
        return fallback_plan(brief, slots)


def _plan_guidance(p: PlannedConcept) -> str:
    return P.render("guidance_plan", signature=p.signature_answer, leads=p.lead_answers,
                    angle=p.angle or "(your choice)")


async def generate_round(brief: Brief, target: str, vibe: str | None, slots: list[int],
                         strategy: str | None = None, judge_model: str | None = None):
    """Generate the given slots. Yields (slot, Checked | Exception) as each finishes."""
    strategy = strategy or settings().concept_strategy

    async def one(slot: int, guidance: str = "", signature: int | None = None):
        try:
            return slot, await generate_one(brief, STRUCTURES[slot], target, vibe, guidance, signature, judge_model)
        except Exception as e:   # one failed concept shouldn't sink the others
            log.exception("concept slot %d failed", slot)
            return slot, e

    if strategy == "sequential":
        done: list[Concept] = []
        for slot in slots:
            guidance = P.render("guidance_others", others="\n".join(_summary(c) for c in done)) if done else ""
            result = await one(slot, guidance)
            if not isinstance(result[1], Exception):
                done.append(result[1].concept)
            yield result
        return

    if strategy == "plan":
        plan = {p.structure: p for p in (await make_plan(brief, target, vibe, slots)).concepts}
        tasks = [one(s, _plan_guidance(plan[STRUCTURES[s]]), plan[STRUCTURES[s]].signature_answer) for s in slots]
    else:
        tasks = [one(s) for s in slots]
    for next_done in asyncio.as_completed(tasks):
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
        ref, raw = await _call(system, messages, Refinement, 0.7, role="refine")
    except ValidationError as e:
        raise llm.LLMError(f"refiner returned invalid JSON: {e}") from e
    if ref.conflict.strip():
        harness.record("concepts", "refine", rule="conflict", model=_model())
        return ref, None
    ref.concept.structure = concept.structure
    checked = await check(brief, ref.concept, target)
    if not checked.clean:
        messages += [{"role": "assistant", "content": raw}, {"role": "user", "content": _fix_message(checked)}]
        try:
            fixed, _ = await _call(system, messages, Refinement, 0.5, role="refine")
            if not fixed.conflict.strip():
                fixed.concept.structure = concept.structure
                ref, checked = fixed, await check(brief, fixed.concept, target)
        except (ValidationError, llm.LLMError):
            log.warning("refinement repair failed; keeping the first result with its findings")
    harness.record("concepts", "refine", rule="applied" if checked.clean else "applied_with_findings", model=_model(),
                   issues=len(checked.issues), inventions=len(checked.inventions))
    return ref, checked
