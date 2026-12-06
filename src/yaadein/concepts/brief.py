"""The gift brief as the concept models see it: basics, the sender's answers word for word, photos with captions,
and anything to leave out. Answers are referenced as [n] (their seq), photos as P1, P2 ...

build_brief() works on plain data (used by evals); load_brief() reads a gift from the database and calls it.
"""

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

import asyncpg

from yaadein.core.db.repo import Q


@dataclass
class Brief:
    gift_id: UUID | None
    basics: dict
    text: str
    usable: set[int] = field(default_factory=set)          # answer seqs a scene may cite
    tapped: set[int] = field(default_factory=set)          # answers that were only a tapped option
    photos: dict[str, UUID] = field(default_factory=dict)  # "P1" -> upload id
    rich: set[int] = field(default_factory=set)            # answers with a specific or emotional fact


def build_brief(basics: dict, answers: list[dict], facts: list[dict], photos: list[dict] = (),
                gift_id: UUID | None = None) -> Brief:
    """answers: {seq, slot, question, answer, tapped, skipped}; facts: {slot, specific, emotional, answer_seq};
    photos: {id, caption, linked_answer_seq, taken_at, description (the photo reader's, optional)}."""
    b = Brief(gift_id=gift_id, basics=basics, text="")
    lines = [f"Sender: {basics['sender_name']}. Recipient: {basics['recipient_name']} "
             f"(the sender calls them \"{basics['nickname']}\"). Relationship: {basics['relationship']}. "
             f"Occasion: {basics['occasion']}. Language: {basics['language']}.",
             "", "The sender's answers ([n]: question -> answer):"]
    avoid = []
    for a in answers:
        if a["slot"] == "avoid":
            avoid.append(a["answer"])
            continue
        if a["skipped"]:
            continue
        b.usable.add(a["seq"])
        if a["tapped"]:
            b.tapped.add(a["seq"])
        lines.append(f"[{a['seq']}] ({a['slot']}) Q: {a['question']}\n     A: {a['answer']}"
                     + ("  (tapped option)" if a["tapped"] else ""))
    b.rich = {f["answer_seq"] for f in facts if f["answer_seq"] in b.usable and f["slot"] not in ("avoid", "photo")
              and (f["specific"] or f["emotional"]) and f["answer_seq"] not in b.tapped}

    if photos:
        lines += ["", "The sender's photos (label: caption / memory it belongs to):"]
        for i, p in enumerate(photos, 1):
            label = f"P{i}"
            b.photos[label] = p["id"]
            memory = f" / memory [{p['linked_answer_seq']}]" if p.get("linked_answer_seq") is not None else ""
            taken = p.get("taken_at")
            lines.append(f"{label}: {p.get('caption') or '(no caption)'}{memory}"
                         + (f", taken {taken:%B %Y}" if isinstance(taken, datetime) else "")
                         + (f" [what it shows, seen by a model, not the sender's words: {p['description']}]"
                            if p.get("description") else ""))
    else:
        lines += ["", "No photos: the gift must work fully without them."]

    lines += ["", "Leave out of the gift: " + ("; ".join(avoid) if avoid else "(nothing mentioned)")]
    b.text = "\n".join(lines)
    return b


async def load_brief(conn: asyncpg.Connection, gift_id: UUID) -> Brief:
    gift = await conn.fetchrow(Q.load_gift, gift_id)
    rows = await conn.fetch(Q.list_answers, gift_id)
    seq_of = {a["id"]: a["seq"] for a in rows}
    basics = {k: gift[k] for k in ("sender_name", "recipient_name", "nickname", "relationship", "occasion", "language")}
    answers = [{"seq": a["seq"], "slot": a["slot"], "question": a["question"], "answer": a["answer"],
                "tapped": a["tapped"], "skipped": a["skipped"]} for a in rows]
    facts = [{"slot": f["slot"], "specific": f["specific"], "emotional": f["emotional"],
              "answer_seq": seq_of.get(f["answer_id"])} for f in await conn.fetch(Q.list_facts, gift_id)]
    photos = [{"id": p["id"], "caption": p["caption"], "linked_answer_seq": seq_of.get(p["linked_answer_id"]),
               "taken_at": p["taken_at"], "description": (p["suggestion"] or {}).get("description")}
              for p in await conn.fetch(Q.list_photos, gift_id)]
    return build_brief(basics, answers, facts, photos, gift_id=gift_id)
