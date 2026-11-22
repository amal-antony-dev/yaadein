"""Sender actions: the body of POST /gifts/{id}/actions. A tagged union on `type`.

The state machine of the gift's current stage decides whether an action is allowed right now.
"""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
PromptId = Annotated[str, StringConstraints(min_length=1, max_length=64)]   # the prompt this action responds to


class Basics(BaseModel):
    type: Literal["basics"]
    sender_name: Short
    recipient_name: Short
    nickname: Short                 # what the sender calls them; "same" if just the name
    relationship: Short
    occasion: Short
    language: Short                 # e.g. "English", "Malayalam / Manglish"


class Answer(BaseModel):
    type: Literal["answer"]
    prompt_id: PromptId
    text: Text
    tapped: bool = False            # the sender tapped one of the offered options


class Skip(BaseModel):
    type: Literal["skip"]
    prompt_id: PromptId


class Done(BaseModel):
    type: Literal["done"]           # "that's enough": end the interview now
    prompt_id: PromptId


class Checkpoint(BaseModel):
    type: Literal["checkpoint"]
    prompt_id: PromptId
    choice: Literal["more", "ideas"]


class Caption(BaseModel):
    type: Literal["caption"]
    photo_id: UUID
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    linked_answer_seq: int | None = None   # which told memory this photo belongs to


class PhotosDone(BaseModel):
    type: Literal["photos_done"]


class Avoid(BaseModel):
    type: Literal["avoid"]
    prompt_id: PromptId
    text: Text
    tapped: bool = False


# ---------- concept stage ----------

class Target(BaseModel):
    type: Literal["target"]
    prompt_id: PromptId
    choice: Literal["both", "desktop"]


class Vibe(BaseModel):
    type: Literal["vibe"]
    prompt_id: PromptId
    mood: Short                     # dreamy, playful, ... or "auto"


class Choose(BaseModel):
    type: Literal["choose"]
    concept_id: int


class MoreIdeas(BaseModel):
    type: Literal["more_ideas"]


class Feedback(BaseModel):
    type: Literal["feedback"]
    concept_id: int                 # the version being refined (must be the current one)
    text: Text
    tapped: bool = False            # one of the offered tweak chips


class Revert(BaseModel):
    type: Literal["revert"]
    concept_id: int


class Accept(BaseModel):
    type: Literal["accept"]
    concept_id: int


INTAKE_ACTIONS = (Basics, Answer, Skip, Done, Checkpoint, Caption, PhotosDone, Avoid)
CONCEPT_ACTIONS = (Target, Vibe, Choose, MoreIdeas, Feedback, Revert, Accept)

Action = Annotated[Basics | Answer | Skip | Done | Checkpoint | Caption | PhotosDone | Avoid
                   | Target | Vibe | Choose | MoreIdeas | Feedback | Revert | Accept,
                   Field(discriminator="type")]


class ActionIn(BaseModel):
    idempotency_key: Annotated[str, StringConstraints(min_length=8, max_length=100)]
    action: Action
