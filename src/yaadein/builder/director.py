"""Calling the Director: one piece of work (a design, a scene's script, the texts), checked by code and repaired
with the exact issues (orchestrator.attempt), on the first Director model and then the fallback.

- A model that can't produce a valid piece within its repairs hands over to the next model.
- A model that is overloaded or unreachable (after the client's own retries) hands over too.
- If every model was unavailable, the LLMError propagates: the job queue retries the build later and it resumes at
  this step. If every model tried and failed the checks, StepFailed: the step decides (simplify, or fail).
"""

import logging
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ValidationError

from yaadein.builder.orchestrator import Made, StepContext, StepFailed, attempt
from yaadein.builder.state import Issue
from yaadein.core import harness, llm
from yaadein.core.config import settings
from yaadein.core.prompts import load_prompts

log = logging.getLogger(__name__)
P = load_prompts(Path(__file__).parent / "prompts" / "director.yaml")
WAIT = 180.0   # background work can wait for rate-limit room


def models() -> list[str]:
    s = settings()
    return list(dict.fromkeys(m for m in (s.director_model, s.director_fallback_model, *s.director_extra_models) if m))


def schema_issues(e: ValidationError, where: str) -> list[Issue]:
    return [Issue(path=".".join(map(str, err["loc"])) or where, rule="schema", message=err["msg"])
            for err in e.errors()[:8]]


async def ask(ctx: StepContext, step: str, key: str, system: str, user: str, schema: type[BaseModel],
              check: Callable[[BaseModel], list[Issue]], max_tokens: int, temperature: float = 0.7) -> BaseModel:
    """The Director's answer as a validated `schema` object that passes `check`. Each attempt is recorded under
    build_steps key "<key>:<model>" (just "<model>" when key is empty)."""
    last: StepFailed | llm.LLMError | None = None
    s = settings()
    for model in models():
        # the extra models stand in only for UNAVAILABLE ones: if a model tried and failed the checks, stop there
        if isinstance(last, StepFailed) and model not in (s.director_model, s.director_fallback_model):
            break
        messages = [{"role": "user", "content": user}]
        reply = {"raw": ""}

        async def produce(issues: list[Issue], model=model, messages=messages, reply=reply) -> Made:
            if issues:   # repair: the reply it gave, then exactly what to fix
                messages.extend([{"role": "assistant", "content": reply["raw"]},
                                 {"role": "user", "content": P.render("repair", issues="\n".join(
                                     f"- {i.path}: {i.message}" for i in issues))}])
            r = await llm.complete_json(model, system, messages, schema, temperature=temperature, max_wait=WAIT,
                                        max_tokens=max_tokens)
            reply["raw"] = r.raw
            return Made(output=r.raw, model=model, tokens=r.tokens, seconds=r.seconds)

        def checked(raw: str) -> list[Issue]:
            try:
                return check(schema.model_validate_json(raw))
            except ValidationError as e:
                return schema_issues(e, step)

        try:
            raw = await attempt(ctx, step, f"{key}:{model}" if key else model, produce, checked)
            return schema.model_validate_json(raw)
        except StepFailed as e:
            log.warning("%s %s with %s failed after repairs: %s", step, key, model, e)
            harness.record("builder", "model_fallback", rule=f"{step}_invalid", model=model)
            last = e
        except llm.LLMError as e:   # overloaded or unreachable after the client's own retries: try the next model
            log.warning("%s %s with %s unavailable: %s", step, key, model, e)
            harness.record("builder", "model_fallback", rule="provider", model=model)
            last = e
    if isinstance(last, llm.LLMError) or last is None:
        raise last or llm.LLMError("no Director model configured")
    raise last
