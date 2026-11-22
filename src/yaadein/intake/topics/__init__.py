"""Interview topic sets per relationship and occasion.

A topic set = the memory slots the interviewer may open + which of them are REQUIRED before the interview can end
(unless the sender skips them). Relationship decides how the story starts (how you met vs. childhood); the occasion
adds what that occasion needs (an apology needs what you want them to know, a congratulation needs the achievement).
"""

from dataclasses import dataclass

COMMON = {
    "favourite_memory": "a favourite shared memory",
    "meaningful_place": "a place that matters to them",
    "inside_joke": "inside jokes, nicknames, shared phrases",
    "their_favourites": "the recipient's favourite things (food, song, colour, hobby...)",
    "what_you_love": "what the sender loves or admires about them",
    "shared_routine": "small rituals or habits they share",
}

BY_RELATIONSHIP = {
    "met": {"how_met": "how they met / how the relationship started"},             # partner, friend
    "family": {"childhood_memory": "an early or childhood memory with them"},       # parent, sibling, ...
}
FAMILY = ("mother", "father", "amma", "achan", "mom", "dad", "parent", "sibling", "brother", "sister",
          "grand", "son", "daughter", "aunt", "uncle", "cousin")

BY_OCCASION = {
    "apology": {
        "slots": {
            "what_happened": "what went wrong, gently and briefly (no blame, no details they don't want to share)",
            "want_them_to_know": "what the sender wants them to know or feel now (the heart of the apology)",
            "going_forward": "what the sender will do differently, or a promise",
        },
        "required": ["want_them_to_know"],
    },
    "birthday": {
        "slots": {"wish_for_them": "a wish or hope for their year ahead"},
        "required": [],
    },
    "anniversary": {
        "slots": {"milestones": "milestones in their time together, and how they've grown"},
        "required": [],
    },
    "congratulations": {
        "slots": {"the_achievement": "what they achieved and what it took",
                  "proud_of": "what the sender is proud of about them"},
        "required": ["the_achievement"],
    },
}


@dataclass(frozen=True)
class TopicSet:
    slots: dict[str, str]
    required: tuple[str, ...]


def topics_for(relationship: str, occasion: str) -> TopicSet:
    rel = relationship.lower()
    family = any(word in rel for word in FAMILY)
    occ = next((k for k in BY_OCCASION if k in occasion.lower()), None)
    extra = BY_OCCASION.get(occ, {"slots": {}, "required": []})
    slots = {**BY_RELATIONSHIP["family" if family else "met"], **COMMON, **extra["slots"]}
    required = ("what_you_love", *extra["required"])
    return TopicSet(slots=slots, required=required)
