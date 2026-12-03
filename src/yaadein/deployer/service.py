"""The sender approves a built gift and publishes it (DESIGN.md §4.5): the `publish` and `new_edit_link` actions.

Approving reserves the link at once (publish.register: the lock's answers hashed, the edit key's hash) and queues
a `publish` job; the deploy worker (deployer/worker.py) stores the files, marks the gift live and smoke-tests it.
The private edit link is returned ONCE, in the action's response: its key is never stored or put in an event. A
lost link is replaced with `new_edit_link` (the old one stops working). The job payload carries ids only.
"""

from uuid import UUID

from yaadein.core import bus, harness, safety, storage
from yaadein.core import published as P
from yaadein.core.config import settings
from yaadein.core.db.pool import acquire
from yaadein.core.db.repo import Q
from yaadein.core.events import add_event
from yaadein.core.gifts import ActionRejected, lock_gift
from yaadein.core.schemas import events as E
from yaadein.core.schemas.actions import EditTexts, NewEditLink, Publish
from yaadein.core.schemas.scene import Manifest
from yaadein.deployer.publish import Lock, PublishFailed, links, register

PUBLISH = "publish"     # the job kind
PUBLISHING = "Publishing your gift…"
PUBLISHED = "Your gift is live. Share the link with them, and keep your edit link private."
FAILED = "We couldn't publish your gift just now. Please try again in a little while."


async def apply_action(gift_id: UUID, key: str, action) -> tuple[bool, dict]:
    """Returns (duplicate, what to show the sender). Raises ActionRejected / Busy."""
    async with harness.collecting(gift_id):
        if isinstance(action, EditTexts):     # the safety check calls a model: before the gift is locked
            await _check_edits(gift_id, action)
        try:
            duplicate, out = await _apply(gift_id, key, action)
        except ActionRejected:
            harness.record("publish", "rejected", action=action.type)
            raise
        if not duplicate:
            harness.confirm()
        return duplicate, out


async def _apply(gift_id: UUID, key: str, action) -> tuple[bool, dict]:
    async with acquire() as conn, conn.transaction():
        gift = await lock_gift(conn, gift_id)
        if await conn.fetchval(Q.idempotency_key_used, gift_id, key):
            return True, {}      # a repeated request: the edit link was already shown (new_edit_link replaces it)
        match action:
            case Publish():
                out = await _publish(conn, gift, action)
            case NewEditLink():
                out = await _new_edit_link(conn, gift)
            case EditTexts():
                out = await _edit_texts(conn, gift, action)
        await conn.execute(Q.claim_idempotency_key, gift_id, key)
    return False, out


async def _publish(conn, gift, a: Publish) -> dict:
    if await conn.fetchrow(Q.published_of_gift, gift["id"]) is not None:
        raise ActionRejected("This gift is already published.")
    build = await conn.fetchrow(Q.latest_build, gift["id"])
    if gift["stage"] != "building" or build is None or build["status"] != "ready" or not build["state"].get("package"):
        raise ActionRejected("Your gift isn't ready yet.")
    lock = Lock(a.lock, list(a.answers), a.question, a.hint)
    try:
        code, edit_key = await register(conn, title=a.title, lock=lock, reveal_at=a.reveal_at, gift_id=gift["id"])
    except PublishFailed as e:
        raise ActionRejected(str(e).capitalize() + ".") from None
    await bus.enqueue(conn, PUBLISH, gift["id"], {"code": code, "build_id": build["id"]})
    await add_event(conn, gift["id"], E.GIFT_PUBLISHING, {"text": PUBLISHING})
    harness.record("publish", "approved", rule=a.lock, on_success=True, reveal=a.reveal_at is not None)
    link, edit_link = links(code, edit_key, settings().public_base_url)
    return {"link": link, "edit_link": edit_link}


async def _ready_build(conn, gift_id: UUID):
    build = await conn.fetchrow(Q.latest_build, gift_id)
    if build is None or build["status"] != "ready" or not build["state"].get("package"):
        raise ActionRejected("Your gift isn't ready yet.")
    if await conn.fetchrow(Q.published_of_gift, gift_id) is not None:
        raise ActionRejected("Your gift is published: change its texts with your edit link.")
    return build


def _edited(build, edits: dict[str, str]) -> tuple[Manifest, Manifest]:
    before = Manifest.model_validate(build["state"]["texts"]["manifest"])
    try:
        return before, P.apply_edits(before, edits)
    except P.EditRejected as e:
        raise ActionRejected(str(e)) from None


async def _check_edits(gift_id: UUID, a: EditTexts) -> None:
    async with acquire() as conn:
        build = await _ready_build(conn, gift_id)
    before, after = _edited(build, a.edits)
    changed = {k: after.editables[k].value for k in a.edits if after.editables[k].value != before.editables[k].value}
    problems = await safety.check(changed)
    if problems:
        raise ActionRejected(" ".join(problems))


async def _edit_texts(conn, gift, a: EditTexts) -> dict:
    build = await _ready_build(conn, gift["id"])
    _, after = _edited(build, a.edits)
    state = dict(build["state"])
    state["texts"] = {**state["texts"], "manifest": after.model_dump(mode="json")}
    await conn.execute("UPDATE builds SET state = $2, updated_at = now() WHERE id = $1", build["id"], state)
    storage.put(f"{state['package']}/manifest.json", after.model_dump_json().encode())   # the preview shows it
    harness.record("publish", "texts_edited", on_success=True, texts=len(a.edits))
    return {"editables": {k: e.value for k, e in after.editables.items()}}


async def _new_edit_link(conn, gift) -> dict:
    row = await conn.fetchrow(Q.published_of_gift, gift["id"])
    if row is None:
        raise ActionRejected("Your gift isn't published yet.")
    key, key_hash = P.new_edit_key()
    await conn.execute(Q.rotate_edit_key, row["code"], key_hash)
    harness.record("publish", "new_edit_link", on_success=True)
    return {"edit_link": links(row["code"], key, settings().public_base_url)[1]}
