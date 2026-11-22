"""The job queue between processes: Postgres table + LISTEN/NOTIFY + a slow safety poll.

    await enqueue(conn, "concepts.generate", gift_id, {"round": 1})     # inside the caller's transaction

    Worker(kinds={"concepts.generate": handle_generate}, on_failed=..., concurrency=4).run()

- enqueue() is part of the caller's transaction, so "state changed" and "job created" commit together.
- Workers wake instantly on NOTIFY, and also poll every POLL_SECONDS in case a notification was missed.
- Claiming uses FOR UPDATE SKIP LOCKED, so two workers never take the same job.
- A claimed job holds a lease. If the worker dies, the lease expires and another worker retries the job.
- A handler that raises gets retried with backoff, up to max_attempts; then the job is failed and on_failed runs
  (e.g. tell the sender). Handlers must be safe to run again (idempotent).
"""

import asyncio
import logging
import os
import socket
from collections.abc import Awaitable, Callable
from uuid import UUID

import asyncpg

from yaadein.core.config import settings
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q

log = logging.getLogger(__name__)
CHANNEL = "jobs"
POLL_SECONDS = 10
RETRY_BACKOFF = (10, 30, 90)   # seconds before attempt 2, 3, 4 ...

Handler = Callable[[asyncpg.Record], Awaitable[None]]
FailedHandler = Callable[[asyncpg.Record], Awaitable[None]]


async def enqueue(conn: asyncpg.Connection, kind: str, gift_id: UUID, payload: dict | None = None,
                  max_attempts: int = 3) -> int:
    return await conn.fetchval(Q.enqueue_job, kind, gift_id, payload or {}, max_attempts)


class Worker:
    def __init__(self, kinds: dict[str, Handler], on_failed: FailedHandler | None = None,
                 concurrency: int = 4, lease_seconds: float = 600):
        self.kinds = kinds
        self.on_failed = on_failed
        self.concurrency = concurrency
        self.lease_seconds = lease_seconds
        self.name = f"{socket.gethostname()}:{os.getpid()}"
        self.wake = asyncio.Event()
        self.running: set[asyncio.Task] = set()
        self.slots = asyncio.Semaphore(concurrency)

    async def run(self) -> None:
        await db.open_pool()
        listener = asyncio.create_task(self._listen())
        log.info("worker %s handling %s (concurrency %d)", self.name, sorted(self.kinds), self.concurrency)
        try:
            while True:
                await self._sweep_dead()
                while await self._start_one():
                    pass
                self.wake.clear()
                try:
                    await asyncio.wait_for(self.wake.wait(), POLL_SECONDS)
                except TimeoutError:
                    pass
        finally:
            listener.cancel()
            await asyncio.gather(*self.running, return_exceptions=True)
            await db.close_pool()

    async def run_until_idle(self) -> None:
        """For tests: process everything that is claimable right now, then return (pool must be open)."""
        while await self._start_one():
            pass
        await asyncio.gather(*self.running)
        await self._sweep_dead()

    async def _start_one(self) -> bool:
        """Claim one job if a slot is free. Returns False when there is nothing to start."""
        if self.slots.locked():
            await self.slots.acquire()   # wait for a free slot, then release and try to claim
            self.slots.release()
        job = await db.fetchrow(Q.claim_job, list(self.kinds), self.name, self.lease_seconds)
        if job is None:
            return False
        await self.slots.acquire()
        task = asyncio.create_task(self._run_job(job))
        self.running.add(task)
        task.add_done_callback(self.running.discard)
        return True

    async def _run_job(self, job: asyncpg.Record) -> None:
        try:
            log.info("job %s %s (gift %s, attempt %d)", job["id"], job["kind"], job["gift_id"], job["attempts"])
            await self.kinds[job["kind"]](job)
            await db.execute(Q.complete_job, job["id"], self.name)
        except Exception as e:
            log.exception("job %s failed (attempt %d/%d)", job["id"], job["attempts"], job["max_attempts"])
            error = f"{type(e).__name__}: {e}"[:2000]
            if job["attempts"] < job["max_attempts"]:
                backoff = RETRY_BACKOFF[min(job["attempts"] - 1, len(RETRY_BACKOFF) - 1)]
                await db.execute(Q.retry_job, job["id"], self.name, error, float(backoff))
            else:
                failed = await db.fetchrow(Q.fail_job, job["id"], self.name, error)
                if failed is not None and self.on_failed:
                    await self.on_failed(failed)
        finally:
            self.slots.release()
            self.wake.set()

    async def _sweep_dead(self) -> None:
        for job in await db.fetch(Q.dead_jobs, list(self.kinds)):
            log.error("job %s %s given up: worker stopped responding", job["id"], job["kind"])
            if self.on_failed:
                await self.on_failed(job)

    async def _listen(self) -> None:
        while True:   # keep a listening connection; reconnect if it drops
            try:
                conn = await asyncpg.connect(settings().database_url)
                await conn.add_listener(CHANNEL, lambda *_: self.wake.set())
                self.wake.set()   # we may have missed notifications while disconnected
                while not conn.is_closed():
                    await asyncio.sleep(5)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("job listener failed; retrying in 2s")
            await asyncio.sleep(2)
