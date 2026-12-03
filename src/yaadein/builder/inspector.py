"""The inspector (DESIGN.md §4.4): checks that look at the gift as a whole, after the play-through. Advisory: their
findings go into the verify report for us and the sender's preview; they never block a build or rewrite a scene.

- storyboard: a vision model compares each scene's screenshot (phone) with what the design says the scene shows.
  Free vision models are unreliable judges, so this informs; it doesn't decide.
- variety: this gift's kit components against recent verified gifts (kit_uses); nearly the same set is a warning
  (gifts should feel made for one person, not stamped from the same few parts).
Phone performance: the play-through measures what the gift loads (too_heavy); frame rate can't be measured honestly
in a software-rendered headless browser, so it is not reported.
"""

import logging
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from yaadein.builder.design import SceneDesign
from yaadein.builder.orchestrator import Made, StepContext
from yaadein.builder.state import Issue
from yaadein.core import harness, llm
from yaadein.core.config import settings
from yaadein.core.db import pool as db
from yaadein.core.prompts import load_prompts

log = logging.getLogger(__name__)
P = load_prompts(Path(__file__).parent / "prompts" / "inspector.yaml")
SIMILAR_GIFT = 0.8        # share of kit components in common with a recent gift (Jaccard)
RECENT = 20


class StoryVerdict(BaseModel):
    matches: bool
    score: int = Field(ge=1, le=5)
    missing: list[str] = []


def _describe(design: SceneDesign) -> str:
    things = "; ".join(o.what for o in design.objects[:5])
    return (f"Place: {design.setting.what}. Things in it: {things}. The recipient will {design.interaction.gesture} "
            f"{design.interaction.target.replace('_', ' ')}. Feeling: {design.beat}.")


async def storyboard(ctx: StepContext, scenes: list[tuple[str, SceneDesign, Path]]) -> list[Issue]:
    """(scene id, its design, its phone screenshot) -> advisory findings for scenes that don't show their design."""
    out: list[Issue] = []
    for sid, design, shot in scenes:
        if not shot.exists():
            continue
        messages = [{"role": "user", "content": P.render("storyboard_user", design=_describe(design)),
                     "images": [shot.read_bytes()]}]
        verdict = None
        for model in settings().judge_models:          # availability first, like the Author's judge
            try:
                r = await llm.complete_json(model, P.render("storyboard_system"), messages, StoryVerdict,
                                            temperature=0.2, max_tokens=800, max_wait=60)
                verdict = StoryVerdict.model_validate_json(r.raw)
                await ctx.spend(Made(output=None, model=model, tokens=r.tokens, seconds=r.seconds))
                break
            except (llm.LLMError, ValidationError) as e:
                log.info("storyboard check with %s unavailable: %s", model, e)
        if verdict is None:
            harness.record("builder", "storyboard_unjudged")
            continue
        harness.record("builder", "storyboard", rule="match" if verdict.matches else "mismatch", score=verdict.score)
        if not verdict.matches or verdict.score <= 2:
            out.append(Issue(path=f"storyboard:{sid}", rule="storyboard", message=(
                f"{sid} may not show its design (a reviewer scored it {verdict.score}/5)"
                + (": missing " + "; ".join(verdict.missing[:4]) if verdict.missing else ""))))
    return out


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


async def variety(build_id: int, kit_refs: set[str]) -> list[Issue]:
    """A warning if this gift's kit components are nearly the same set as a recent verified gift's."""
    rows = await db.fetch("SELECT build_id, array_agg(ref) refs FROM kit_uses WHERE build_id <> $1 AND build_id IN "
                          "(SELECT DISTINCT build_id FROM kit_uses WHERE build_id <> $1 ORDER BY build_id DESC LIMIT $2) "
                          "GROUP BY build_id", build_id, RECENT)
    close = max(((jaccard(kit_refs, set(r["refs"])), r["build_id"]) for r in rows), default=(0.0, None))
    if close[0] >= SIMILAR_GIFT:
        harness.record("builder", "similar_gift", score=round(close[0], 2))
        return [Issue(path="gift:variety", rule="similar_gift", message=(
            f"this gift uses nearly the same kit components as a recent gift ({close[0]:.0%} in common): fine for "
            f"one gift, a signal if it keeps happening"))]
    return []
