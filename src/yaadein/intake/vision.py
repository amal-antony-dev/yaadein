"""The photo reader (M5 slice 2): a vision model looks at each photo the sender adds and suggests a caption, the told
memory it probably belongs to, and a plain description of what it shows.

Code decides, the model suggests:
- It runs after the upload is stored, in the background: the upload never waits for it, and a failure (a model
  down, a reply that breaks the rules twice) just means no suggestion; the sender writes their own.
- Code checks the reply: lengths, plain text, a memory number that exists. One repair with the exact issues.
- The suggestion is stored apart from the sender's own caption and link (uploads.suggestion), and shown as chips
  the sender taps to use; nothing is used until they do. The description goes into the gift brief, marked as seen
  by a model (concepts/brief.py), so the idea and design models know what a photo shows.

Only the 512 px thumbnail is sent. Free tiers may train on what they're sent: development photos only (fictional or
public-domain, no people); real senders need a paid tier (DESIGN.md §2.1).
"""

import asyncio
import logging
import re
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ValidationError

from yaadein.core import harness, llm, models, storage
from yaadein.core.db import pool as db
from yaadein.core.events import add_event
from yaadein.core.prompts import load_prompts
from yaadein.core.schemas import events as E

log = logging.getLogger(__name__)
P = load_prompts(Path(__file__).parent / "prompts" / "photo_reader.yaml")
MAX_CAPTION, MAX_DESCRIPTION = 60, 160
MAX_TOKENS = 400
EMOJI = re.compile(r"[\U0001F300-\U0001FAFF☀-➿]")
MARKUP = re.compile(r"[#@<>\[\]{}*_`]|https?://")
_running: set[asyncio.Task] = set()       # keep background tasks referenced until they finish


class Suggestion(BaseModel):
    description: str
    caption: str
    memory: int | None = None


def issues(s: Suggestion, memories: dict[int, str], names: list[str]) -> list[str]:
    out = []
    for field, text, limit in (("description", s.description, MAX_DESCRIPTION), ("caption", s.caption, MAX_CAPTION)):
        if not text.strip():
            out.append(f"{field}: write it")
        elif len(text) > limit:
            out.append(f"{field}: {len(text)} characters; at most {limit}")
        if EMOJI.search(text) or MARKUP.search(text):
            out.append(f"{field}: plain words only (no emojis, tags, links or markup)")
    if s.memory is not None and s.memory not in memories:
        out.append(f"memory: {s.memory} isn't one of the told memories ({', '.join(map(str, memories)) or 'none'}); "
                   f"use one of them or null")
    said = f"{s.caption} {s.description}".lower()
    if any(n and re.search(rf"(?<!\w){re.escape(n.lower())}(?!\w)", said) for n in names):
        out.append("never name anyone: describe what is visible")
    return out


async def suggest(gift_id: UUID, upload_id: UUID, memories: dict[int, str], names: list[str]) -> Suggestion | None:
    """Looks at one photo and stores a checked suggestion (and tells the sender's page). None if there is none."""
    row = await db.fetchrow("SELECT thumb_key FROM uploads WHERE id = $1 AND gift_id = $2 AND deleted_at IS NULL",
                            upload_id, gift_id)
    if row is None or not row["thumb_key"]:
        return None
    image = await asyncio.to_thread(storage.get, row["thumb_key"])
    model = models.first("photo_reader")
    listing = "\n".join(f"{seq}: {label}" for seq, label in memories.items()) or "(none told)"
    messages = [{"role": "user", "content": P.render("user", memories=listing), "images": [image]}]
    for attempt in range(2):
        try:
            r = await llm.complete_json(model, P.render("system"), messages, Suggestion, temperature=0.3,
                                        max_tokens=MAX_TOKENS)
        except llm.LLMError as e:
            log.warning("photo reader unavailable: %s", e)
            harness.record("intake", "photo_suggestion", rule="unavailable", model=model)
            return None
        try:
            s = Suggestion.model_validate_json(r.raw)
            found = issues(s, memories, names)
        except ValidationError as e:
            s, found = None, [f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()[:5]]
        if not found:
            break
        harness.record("intake", "photo_suggestion_repair", rule=found[0].split(":")[0], model=model)
        messages += [{"role": "assistant", "content": r.raw},
                     {"role": "user", "content": P.render("repair", issues="\n".join(f"- {i}" for i in found))}]
    else:
        harness.record("intake", "photo_suggestion", rule="invalid", model=model)
        return None
    stored = {"caption": s.caption.strip(), "memory_seq": s.memory, "description": s.description.strip(), "model": model}
    async with db.acquire() as conn, conn.transaction():
        if not await conn.fetchval("UPDATE uploads SET suggestion = $3 WHERE id = $1 AND gift_id = $2 "
                                   "AND deleted_at IS NULL RETURNING id", upload_id, gift_id, stored):
            return None                                  # removed meanwhile
        await add_event(conn, gift_id, E.PHOTO_SUGGESTED, {"photo_id": str(upload_id), **public(stored, memories)})
    harness.record("intake", "photo_suggestion", rule="linked" if s.memory is not None else "caption_only", model=model)
    return s


def public(stored: dict | None, memories: dict[int, str]) -> dict:
    """What the sender's page shows: the caption and the memory (with its label), not the model's description."""
    if not stored:
        return {"suggestion": None}
    seq = stored.get("memory_seq")
    return {"suggestion": {"caption": stored.get("caption") or "", "memory_seq": seq,
                           "memory_label": memories.get(seq) if seq is not None else None}}


def start(gift_id: UUID, upload_id: UUID, memories: dict[int, str], names: list[str]) -> None:
    """Runs suggest() in the background (with its own harness block), after the upload's transaction committed."""
    async def run():
        async with harness.collecting(gift_id):
            try:
                await suggest(gift_id, upload_id, memories, names)
            except Exception:   # noqa: BLE001 (a suggestion is optional: never let it break anything)
                log.exception("photo suggestion failed")
                harness.record("intake", "photo_suggestion", rule="error")
    task = asyncio.create_task(run())
    _running.add(task)
    task.add_done_callback(_running.discard)
