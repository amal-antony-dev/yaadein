"""Event store per gift and LISTEN/NOTIFY, feeding the SSE stream.

- add_event() inserts an event inside the caller's transaction; Postgres NOTIFYs on commit, so nobody ever sees an
  event whose state change wasn't saved.
- EventHub keeps ONE listening connection per process and wakes the SSE streams of the affected gift.
  NOTIFY only carries {gift_id, seq}; streams read the event rows themselves (events_after), so a missed or
  duplicated notification can't lose or repeat an event.
"""

import asyncio
import json
import logging
from collections import defaultdict
from typing import Any
from uuid import UUID

import asyncpg

from yaadein.core.config import settings
from yaadein.core.db.repo import Q

log = logging.getLogger(__name__)
CHANNEL = "gift_events"


async def add_event(conn: asyncpg.Connection, gift_id: UUID, type_: str, data: dict[str, Any]) -> int:
    return await conn.fetchval(Q.insert_event, gift_id, type_, data)


class EventHub:
    def __init__(self) -> None:
        self._subscribers: dict[UUID, set[asyncio.Event]] = defaultdict(set)
        self._conn: asyncpg.Connection | None = None
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        if self._conn and not self._conn.is_closed():
            await self._conn.close()

    def subscribe(self, gift_id: UUID) -> asyncio.Event:
        """Returns an Event that is set whenever new events may exist for this gift."""
        wake = asyncio.Event()
        self._subscribers[gift_id].add(wake)
        return wake

    def unsubscribe(self, gift_id: UUID, wake: asyncio.Event) -> None:
        subs = self._subscribers.get(gift_id)
        if subs:
            subs.discard(wake)
            if not subs:
                del self._subscribers[gift_id]

    def _on_notify(self, _conn, _pid, _channel, payload: str) -> None:
        try:
            gift_id = UUID(json.loads(payload)["gift_id"])
        except (ValueError, KeyError):
            log.warning("bad notify payload: %s", payload)
            return
        for wake in self._subscribers.get(gift_id, ()):
            wake.set()

    async def _run(self) -> None:
        while True:  # keep the listening connection alive; reconnect if it drops
            try:
                self._conn = await asyncpg.connect(settings().database_url)
                await self._conn.add_listener(CHANNEL, self._on_notify)
                for subs in self._subscribers.values():  # wake everyone: they re-read from the DB
                    for wake in subs:
                        wake.set()
                while not self._conn.is_closed():
                    await asyncio.sleep(5)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("event listener connection failed; retrying in 2s")
            await asyncio.sleep(2)


hub = EventHub()
