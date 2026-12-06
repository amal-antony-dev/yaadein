"""Which model does what: one table, role -> models in order (the first is used; the rest stand in when it is
unavailable, where a role supports that).

    uv run python -m yaadein.core.models        print the table

Defaults come from the per-role settings (gemini_model, concept_model, director_*, author_models ...), so an
existing .env keeps working; MODELS in .env overrides any role, as JSON: MODELS='{"director": ["gemini-3.6-flash"]}'.
Free tiers are for development only; real senders need paid models (DESIGN.md §2.1).
"""

from yaadein.core.config import settings

ROLES = {   # role -> what it does
    "interviewer": "asks the sender about their memories (intake)",
    "photo_reader": "looks at each photo the sender adds and suggests a caption and its memory (needs vision)",
    "concepts": "writes and refines the gift ideas",
    "concept_judge": "checks the ideas are faithful to what the sender said",
    "planner": "plans three different ideas",
    "director": "designs the gift, writes each scene and the letter (2 primary models, then stand-ins)",
    "matcher": "matches designed things to kit components",
    "texts_checker": "reviews the letter: faithful, safe, nothing left out",
    "safety": "checks texts a sender edits",
    "author": "writes new components (availability first)",
    "judge": "looks at renders: components, storyboard (needs vision)",
}
DIRECTOR_PRIMARY = 2   # beyond these, director models only stand in for unavailable ones, never for failed checks


def _defaults() -> dict[str, list[str]]:
    s = settings()
    return {
        "interviewer": [s.gemini_model],
        "photo_reader": [s.gemini_model],
        "concepts": [s.concept_model],
        "concept_judge": [s.judge_model or s.concept_model],
        "planner": [s.planner_model or s.concept_model],
        "director": [s.director_model, s.director_fallback_model, *s.director_extra_models],
        "matcher": [s.matcher_model],
        "texts_checker": [s.texts_checker_model],
        "safety": [s.texts_checker_model, "openai/gpt-oss-20b"],
        "author": list(s.author_models),
        "judge": list(s.judge_models),
    }


def for_role(role: str) -> list[str]:
    if role not in ROLES:
        raise KeyError(f"no model role '{role}' (roles: {', '.join(ROLES)})")
    chosen = settings().models.get(role) or _defaults()[role]
    return list(dict.fromkeys(m for m in chosen if m))


def first(role: str) -> str:
    return for_role(role)[0]


def table() -> dict[str, list[str]]:
    return {role: for_role(role) for role in ROLES}


if __name__ == "__main__":
    for role, chain in table().items():
        print(f"{role:<14} {' -> '.join(chain):<90} {ROLES[role]}")
