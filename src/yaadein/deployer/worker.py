"""Deploy worker: publishes approved gifts (the `publish` job queued by deployer/service.py).

    uv run python -m yaadein.deployer.worker

Each job: store the built package's files under the reserved link, mark it live, smoke-test the live link
(deployer/publish.go_live), then the gift is 'published' and the sender gets the link. A failed attempt removes
its files and leaves the record 'publishing', so the queue's retry starts clean; when the retries are used up the
record is marked failed and the sender may approve again. Retried jobs after success do nothing twice.
"""

import asyncio
import logging

import asyncpg

from yaadein.builder.package import prefix
from yaadein.core import bus, harness, storage
from yaadein.core.config import settings
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q
from yaadein.core.events import add_event
from yaadein.core.schemas import events as E
from yaadein.deployer import service
from yaadein.deployer.publish import go_live

log = logging.getLogger(__name__)
LEASE_SECONDS = 10 * 60      # a player build plus the smoke test


async def handle_publish(job: asyncpg.Record) -> None:
    async with harness.collecting(job["gift_id"]):
        code, build_id = job["payload"]["code"], job["payload"]["build_id"]
        s = settings()
        await go_live(code, storage.local_path(prefix(build_id)),
                      base_url=s.public_base_url if s.publish_smoke_test else None)
        async with db.acquire() as conn, conn.transaction():
            gift = await conn.fetchrow(Q.load_gift_for_update, job["gift_id"])
            if gift["stage"] != "published":
                await conn.execute(Q.set_gift_stage, job["gift_id"], "published")
                await add_event(conn, job["gift_id"], E.GIFT_PUBLISHED,
                                {"text": service.PUBLISHED, "link": f"{s.public_base_url.rstrip('/')}/g/{code}/"})
        harness.record("publish", "published")
        harness.confirm()


async def handle_failed(job: asyncpg.Record) -> None:
    """Every attempt failed: the reserved link is given up and the sender may approve again."""
    async with harness.collecting(job["gift_id"]):
        await db.execute(Q.mark_published_failed, job["payload"]["code"])
        async with db.acquire() as conn:
            await add_event(conn, job["gift_id"], E.GIFT_PUBLISH_FAILED, {"message": service.FAILED})
        harness.record("publish", "failed", attempts=job["attempts"])


def worker(concurrency: int = 1) -> bus.Worker:
    return bus.Worker(kinds={service.PUBLISH: handle_publish}, on_failed=handle_failed, concurrency=concurrency,
                      lease_seconds=LEASE_SECONDS)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    asyncio.run(worker().run())
