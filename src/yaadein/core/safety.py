"""A safety check on texts a sender edits (before and after publishing): the gift's words are the sender's own,
to someone they care about, so the bar is harm, not taste.

Flagged: hateful or harassing text, threats, slurs, sexual content involving minors, encouragement of self-harm.
Fine (never flagged): personal, emotional, sad, critical, sarcastic, romantic or intimate-but-tasteful writing.
Only the changed texts are checked. If no model is available the edit goes through (it is the sender's own text in
a private gift) and the gap is recorded as a harness signal.
"""

import logging

from pydantic import BaseModel

from yaadein.core import harness, llm

log = logging.getLogger(__name__)
SYSTEM = """You check texts a person wrote for a private gift to someone they care about (a birthday, an
anniversary, an apology). Flag ONLY real harm: hateful or harassing text, threats, slurs, sexual content involving
minors, encouragement of self-harm. Personal, emotional, sad, critical, sarcastic, romantic or tasteful intimate
writing is fine: never flag it. Reply with JSON only: {"safe": true, "problems": []}, or "safe": false with one
short, kind sentence per problem (which text, and why) for the person."""


class Verdict(BaseModel):
    safe: bool
    problems: list[str] = []


def models() -> list[str]:
    from yaadein.core import models as table
    return table.for_role("safety")


async def check(texts: dict[str, str]) -> list[str]:
    """Problems to show the sender (empty: fine). texts: editable id -> new text."""
    from yaadein.core.config import settings
    if not texts or not settings().safety_check:
        return []
    user = "\n".join(f"[{k}] {v}" for k, v in texts.items())
    for model in models():
        try:
            r = await llm.complete_json(model, SYSTEM, [{"role": "user", "content": user}], Verdict, temperature=0.0,
                                        max_tokens=600)
            v = Verdict.model_validate_json(r.raw)
            harness.record("safety", "checked", rule="safe" if v.safe else "flagged", model=model, texts=len(texts))
            return [] if v.safe else (v.problems or ["One of these texts can't go in a gift. Please change it."])
        except Exception as e:   # noqa: BLE001 (unavailable or a bad reply: try the next model)
            log.info("safety check with %s failed: %s", model, e)
    harness.record("safety", "unchecked", texts=len(texts))
    return []
