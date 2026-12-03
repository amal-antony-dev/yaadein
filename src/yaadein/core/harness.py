"""Harness signals: record what the harnesses do (rule breaks, repairs, fallbacks, sender signals) for the
health report and the change protocol (DESIGN.md §8).

    async with harness.collecting(gift_id):        # around one step (an action, a job)
        harness.record("intake", "regenerate", rule="we_word", model=m)
        ...
    # written once on exit, also when the step failed (that's when the signals matter most)

    harness.record("intake", "skip", rule=slot, on_success=True)   # only kept if harness.confirm() runs
    harness.confirm()                                              # call after the step succeeded

Recording never raises and never slows a step: events are buffered in memory (a context variable, so parallel
tasks started inside the block share the buffer) and written once on their own connection. Outside a collecting
block, record() only logs. NEVER put personal content in an event: rule names, topic names, counts, models only.
"""

import logging
from contextlib import asynccontextmanager
from contextvars import ContextVar
from uuid import UUID

log = logging.getLogger(__name__)
_buffer: ContextVar[dict | None] = ContextVar("harness_buffer", default=None)
_warned: set[bool] = set()


def record(stage: str, kind: str, rule: str | None = None, model: str | None = None, on_success: bool = False,
           **details) -> None:
    """on_success=True: a sender signal that only counts if the step completes (call confirm())."""
    buf = _buffer.get()
    if buf is None:   # outside a collecting block: the event is lost. Say so (once), so a gap can't hide.
        if not _warned:
            _warned.add(True)
            log.warning("harness event %s.%s recorded outside harness.collecting(): not saved (wrap the step)",
                        stage, kind)
        log.debug("harness %s.%s rule=%s model=%s %s", stage, kind, rule, model, details)
        return
    (buf["pending"] if on_success else buf["events"]).append((stage, kind, rule, model, details))


def active() -> bool:
    """Whether signals recorded now will be saved (a collecting block is open)."""
    return _buffer.get() is not None


def confirm() -> None:
    """The step succeeded: keep its on_success signals."""
    buf = _buffer.get()
    if buf is not None:
        buf["events"] += buf["pending"]
        buf["pending"] = []


@asynccontextmanager
async def collecting(gift_id: UUID | None):
    token = _buffer.set({"events": [], "pending": []})
    try:
        yield
    finally:
        events = (_buffer.get() or {}).get("events", [])   # unconfirmed sender signals are dropped
        _buffer.reset(token)
        await _write(gift_id, events)


async def _write(gift_id: UUID | None, events: list) -> None:
    if not events:
        return
    try:
        from yaadein.core.db import pool as db
        async with db.acquire() as conn:
            await conn.executemany(
                "INSERT INTO harness_events (stage, kind, rule, model, gift_id, details) VALUES ($1,$2,$3,$4,$5,$6)",
                [(s, k, r, m, gift_id, d) for s, k, r, m, d in events])
    except Exception:   # telemetry must never break the product
        log.exception("could not write %d harness events", len(events))
