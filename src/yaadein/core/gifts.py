"""Shared by every stage's state machine: locking a gift for one step, and the errors steps raise."""

from uuid import UUID

import asyncpg

from yaadein.core.db.repo import Q


class ActionRejected(Exception):
    """The action isn't valid in the gift's current state (shown to the sender as a gentle error)."""


class Busy(Exception):
    """The gift is in the middle of another step."""


async def lock_gift(conn: asyncpg.Connection, gift_id: UUID) -> asyncpg.Record:
    """Lock the gift row for this transaction without waiting. Refuses while another step holds it, or while a
    model step's busy lease is live."""
    try:
        gift = await conn.fetchrow(Q.lock_gift_nowait, gift_id)
    except asyncpg.LockNotAvailableError:
        raise Busy("Still working on your last answer…") from None
    if gift["busy_until"] is not None and gift["busy_until"] > await conn.fetchval("SELECT now()"):
        raise Busy("Still working on your last answer…")
    return gift
