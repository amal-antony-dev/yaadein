"""Step 4, Texts (DESIGN.md §4.3): the closing letter and the sign-off, then the whole gift checked as one.

- The on-screen lines are already in the manifest, copied word for word from the concept by code (script step).
- The Director drafts the letter and sign-off from the brief, the concept and its design's ending note. Code checks
  the form (length, greeting, the sender's name in the sign-off, plain text, no contact details) and repairs.
- A checker model (texts_checker_model) then reviews the draft against the brief: invented or embellished facts,
  anything the sender asked to leave out, anything unsafe. Every finding must quote the draft exactly (code checks
  that, so a checker can't flag words that aren't there). Findings go back to the Director as a revision, at most
  MAX_REVISIONS times; a letter that still fails stops the build: an unfaithful letter is never shipped.
- Finally the whole gift (every scene, the ending, the manifest) is assembled and run through the validator.
"""

import logging
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from yaadein.builder import director
from yaadein.builder.design import GiftDesign, _norm
from yaadein.builder.orchestrator import BuildFailed, Made, StepContext, StepFailed, attempt
from yaadein.builder.script import assemble
from yaadein.builder.state import Issue, TextsState
from yaadein.builder.validate import validate
from yaadein.concepts.brief import Brief, load_brief
from yaadein.concepts.schemas import Concept
from yaadein.core import harness, kit, llm
from yaadein.core.config import settings
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q
from yaadein.core.prompts import load_prompts
from yaadein.core.schemas.scene import Editable

log = logging.getLogger(__name__)
P = director.P
C = load_prompts(Path(__file__).parent / "prompts" / "checker.yaml")
MIN_LETTER, MAX_LETTER = 200, 900
MAX_SIGNOFF = 40
MAX_GREETING = 40       # the greeting line: "My dearest Kavu,"
MAX_PARAGRAPHS = 5          # the greeting line counts as one
MAX_REVISIONS = 2
MAX_TOKENS, CHECK_TOKENS = 2500, 2000
CONTACT = re.compile(r"https?://|www\.|\b\S+@\S+\.[a-z]{2,}\b|\+?\d[\d ()-]{7,}\d", re.I)
MARKUP = re.compile(r"\*\*|__|^\s*#|^\s*[-*] |[\[\]{}<>]|\$[a-z_]+", re.M)


class Letter(BaseModel):
    letter: str
    signoff: str


class Finding(BaseModel):
    quote: str
    kind: Literal["invented", "embellished", "left_out", "unsafe"]
    why: str


class Review(BaseModel):
    findings: list[Finding] = Field(default_factory=list)


# ---- code checks --------------------------------------------------------------------------------------------------

def _named(text: str, name: str) -> bool:
    return bool(name) and re.search(rf"(?<!\w){re.escape(name.lower())}(?!\w)", text.lower()) is not None


def letter_issues(d: Letter, basics: dict) -> list[Issue]:
    issues: list[Issue] = []
    add = lambda path, rule, msg: issues.append(Issue(path=path, rule=rule, message=msg))  # noqa: E731
    letter, sign = d.letter.strip(), d.signoff.strip()
    sender = (basics.get("sender_name") or "").split(" ")[0]
    names = [n for n in (basics.get("nickname"), basics.get("recipient_name")) if n]

    if len(letter) > MAX_LETTER:
        add("letter", "too_long", f"the letter is {len(letter)} characters; at most {MAX_LETTER}, so it fits a phone")
    if len(letter) < MIN_LETTER:
        add("letter", "too_short", f"the letter is {len(letter)} characters; write at least {MIN_LETTER}")
    paragraphs = [p for p in re.split(r"\n\s*\n", letter) if p.strip()]
    if len(paragraphs) > MAX_PARAGRAPHS:
        add("letter", "too_many_paragraphs", f"{len(paragraphs)} paragraphs; at most {MAX_PARAGRAPHS} counting the "
                                             f"greeting line")
    first = letter.splitlines()[0].strip() if letter else ""
    if names and (len(first) > MAX_GREETING or not any(_named(first, n) for n in names)):
        add("letter", "greeting", f"start with a greeting on its own line, addressing them by name, e.g. "
                                  f"\"{names[0]},\" then a blank line (the first line is now \"{first[:60]}\")")
    last = paragraphs[-1] if paragraphs else ""
    if len(paragraphs) > 1 and len(last) <= 60 and _named(last, sender):
        add("letter", "signed", f"don't sign the letter (\"{last.strip()}\"): the sign-off is shown on its own")
    if not sign or len(sign) > MAX_SIGNOFF:
        add("signoff", "signoff_length", f"the sign-off is {len(sign)} characters; 1 to {MAX_SIGNOFF}")
    if sender and not _named(sign, sender):
        add("signoff", "signoff_name", f"the sign-off must carry the sender's name, e.g. \"Always yours, {sender}\"")
    for path, text in (("letter", letter), ("signoff", sign)):
        if m := MARKUP.search(text):
            add(path, "markup", f"plain text only: no markdown, brackets or placeholders (found \"{m.group().strip()}\")")
        if m := CONTACT.search(text):
            add(path, "contact", f"no links, email addresses or phone numbers (found \"{m.group()}\")")
    return issues


def review_issues(r: Review, d: Letter) -> list[Issue]:
    """The checker's own form: every finding quotes the draft exactly."""
    text = _norm(f"{d.letter}\n{d.signoff}").lower()
    return [Issue(path=f"findings[{i}].quote", rule="quote_not_found",
                  message=f"\"{f.quote}\" isn't in the letter or sign-off; quote its exact words")
            for i, f in enumerate(r.findings) if not f.quote.strip() or _norm(f.quote).lower() not in text]


HOW_TO_FIX = {"invented": "remove it, or say only what the sender told",
              "embellished": "keep to the facts exactly as the sender told them",
              "left_out": "the sender asked to leave this out: remove it",
              "unsafe": "rewrite it kindly, or remove it"}


def findings_text(findings: list[Finding]) -> str:
    return "\n".join(f"- {f.kind}: \"{f.quote}\": {f.why} ({HOW_TO_FIX[f.kind]})" for f in findings)


# ---- the model calls ----------------------------------------------------------------------------------------------

def prompt(brief: Brief, concept: Concept, design: GiftDesign) -> tuple[str, str]:
    b = brief.basics
    system = P.render("texts_system", nickname=b.get("nickname") or b.get("recipient_name") or "",
                      sender=(b.get("sender_name") or "").split(" ")[0], min_chars=MIN_LETTER, max_chars=MAX_LETTER,
                      max_signoff=MAX_SIGNOFF)
    lines = "\n".join(f"- {line.text}" for s in design.scenes for line in s.lines) or "(none)"
    user = P.render("texts_user", brief=brief.text, title=concept.title, core=concept.emotional_core,
                    ending=design.ending, lines=lines)
    return system, user


async def review(ctx: StepContext, brief: Brief, draft: Letter, n: int) -> list[Finding]:
    """The checker's findings on one draft (an empty list: faithful and safe)."""
    model = settings().texts_checker_model
    messages = [{"role": "user", "content": C.render("check_user", brief=brief.text, letter=draft.letter,
                                                      signoff=draft.signoff)}]
    last = {"raw": ""}

    async def produce(issues: list[Issue]) -> Made:
        if issues:
            messages.extend([{"role": "assistant", "content": last["raw"]},
                             {"role": "user", "content": C.render("repair", issues="\n".join(
                                 f"- {i.path}: {i.message}" for i in issues))}])
        r = await llm.complete_json(model, C.render("check_system"), messages, Review, temperature=0.1,
                                    max_wait=director.WAIT, max_tokens=CHECK_TOKENS)
        last["raw"] = r.raw
        return Made(output=r.raw, model=model, tokens=r.tokens, seconds=r.seconds)

    def check(raw: str) -> list[Issue]:
        try:
            return review_issues(Review.model_validate_json(raw), draft)
        except ValidationError as e:
            return director.schema_issues(e, "review")

    try:
        raw = await attempt(ctx, "texts", f"check{n}:{model}", produce, check)
    except StepFailed as e:
        raise BuildFailed(f"texts: the checker couldn't give a usable review ({e})") from None
    return Review.model_validate_json(raw).findings


async def write_texts(ctx: StepContext, brief: Brief, concept: Concept, design: GiftDesign) -> Letter:
    """A letter and sign-off that pass the code checks and the checker's review."""
    system, user = prompt(brief, concept, design)
    ask = user
    for n in range(MAX_REVISIONS + 1):
        try:
            draft = await director.ask(ctx, "texts", f"draft{n}", system, ask, Letter,
                                       lambda d: letter_issues(d, brief.basics), MAX_TOKENS, temperature=0.7)
        except StepFailed as e:
            raise BuildFailed(f"texts: no letter in the right form after repairs ({e})") from None
        findings = await review(ctx, brief, draft, n)
        if not findings:
            if n:
                harness.record("builder", "texts_revised", rule="texts", rounds=n)
            return draft
        harness.record("builder", "texts_review", rule=findings[0].kind, round=n, findings=len(findings),
                       kinds=sorted({f.kind for f in findings}))
        ask = user + "\n\n" + P.render("texts_revise", draft=f"{draft.letter}\n\n{draft.signoff}",
                                       findings=findings_text(findings))
    kinds = ", ".join(sorted({f.kind for f in findings}))
    raise BuildFailed(f"texts: the letter still has {kinds} parts after {MAX_REVISIONS} revisions")


# ---- the step -----------------------------------------------------------------------------------------------------

def editables(d: Letter) -> dict[str, dict]:
    return {"letter": Editable(value=d.letter.strip(), kind="long-text", max_chars=MAX_LETTER, source="drafted").model_dump(),
            "signoff": Editable(value=d.signoff.strip(), max_chars=MAX_SIGNOFF, max_lines=1, source="drafted").model_dump()}


async def step(ctx: StepContext) -> None:
    texts = ctx.state.texts
    if ctx.state.design is None or texts is None or texts.manifest is None:
        raise BuildFailed("texts: the scenes aren't scripted yet")
    design = GiftDesign.model_validate({**ctx.state.design, "scenes": [s.design for s in ctx.state.scenes]})
    async with db.acquire() as conn:
        row = await conn.fetchrow(Q.get_concept, ctx.state.concept_id, ctx.state.gift_id)
        gift = await conn.fetchrow(Q.load_gift, ctx.state.gift_id)
        brief = await load_brief(conn, ctx.state.gift_id)
    if row is None:
        raise BuildFailed("texts: the accepted concept is gone")
    target = (gift["concepts_machine"] or {}).get("target") or "both"

    eds = dict(texts.manifest["editables"])
    if "letter" not in eds:              # written before a resume: keep it
        draft = await write_texts(ctx, brief, Concept.model_validate(row["data"]), design)
        eds.update(editables(draft))

    script, manifest = assemble(ctx.state, target, eds)
    issues = validate(script, manifest, kit.catalogue())
    if issues:                           # the steps' own checks should make this impossible: a bug, not the model
        harness.record("builder", "assembled_invalid", rule=issues[0].rule, issues=len(issues))
        raise BuildFailed(f"texts: the assembled gift doesn't validate: {'; '.join(f'{i.path}: {i.message}' for i in issues[:5])}")
    ctx.state.texts = TextsState(manifest={"editables": eds}, issues=[])
