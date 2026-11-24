"""Rules the code enforces on every generated question (the model is asked to follow them, but doesn't always).

Returns the correction to send back to the model; the wording lives in prompts/interviewer.yaml.
"""

import re
from difflib import SequenceMatcher

from yaadein.core.prompts import Prompts

# first-person plural: the interviewer is not part of their story
WE_WORDS = re.compile(r"\b(we|us|our|njangal|njangalude|nammal|nammude|namukk\w*|hum|hamara|hamare|hamari)\b",
                      re.IGNORECASE)
SIMILAR = 0.6   # questions at least this similar to an earlier one get regenerated


def question_problem(P: Prompts, question: str, earlier_questions: list[str]) -> tuple[str, str] | None:
    """Return (rule name, correction for the model), or None if the question is fine."""
    if m := WE_WORDS.search(question):
        return "we_word", P.render("we_word", word=m.group(0))
    if question.count("?") > 1:
        return "multiple_questions", P.render("multiple_questions")
    for q in earlier_questions:
        if SequenceMatcher(None, question.lower(), q.lower()).ratio() >= SIMILAR:
            return "too_similar", P.render("too_similar", earlier=q)
    return None
