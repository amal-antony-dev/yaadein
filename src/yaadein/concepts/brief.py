"""The gift brief as the concept models see it: basics, the sender's answers word for word, photos with captions,
and anything to leave out. Answers are referenced as [n] (their seq), photos as P1, P2 ...
"""

from dataclasses import dataclass, field
from uuid import UUID

import asyncpg

from yaadein.core.db.repo import Q


@dataclass
class Brief:
    gift_id: UUID
    basics: dict
    text: str
    usable: set[int] = field(default_factory=set)        # answer seqs a scene may cite
    tapped: set[int] = field(default_factory=set)        # answers that were only a tapped option
    photos: dict[str, UUID] = field(default_factory=dict)  # "P1" -> upload id
    rich: set[int] = field(default_factory=set)          # answers with a specific or emotional fact


async def load_brief(conn: asyncpg.Connection, gift_id: UUID) -> Brief:
    gift = await conn.fetchrow(Q.load_gift, gift_id)
    answers = await conn.fetch(Q.list_answers, gift_id)
    facts = await conn.fetch(Q.list_facts, gift_id)
    photos = await conn.fetch(Q.list_photos, gift_id)
    basics = {k: gift[k] for k in ("sender_name", "recipient_name", "nickname", "relationship", "occasion", "language")}
    seq_of = {a["id"]: a["seq"] for a in answers}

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
    b.rich = {seq_of[f["answer_id"]] for f in facts
              if f["answer_id"] in seq_of and (f["specific"] or f["emotional"]) and f["slot"] != "avoid"}

    if photos:
        lines += ["", "The sender's photos (label: caption / memory it belongs to):"]
        for i, p in enumerate(photos, 1):
            label = f"P{i}"
            b.photos[label] = p["id"]
            memory = f" / memory [{seq_of[p['linked_answer_id']]}]" if p["linked_answer_id"] in seq_of else ""
            lines.append(f"{label}: {p['caption'] or '(no caption)'}{memory}"
                         + (f", taken {p['taken_at']:%B %Y}" if p["taken_at"] else ""))
    else:
        lines += ["", "No photos: the gift must work fully without them."]

    lines += ["", "Leave out of the gift: " + ("; ".join(avoid) if avoid else "(nothing mentioned)")]
    b.text = "\n".join(lines)
    return b
