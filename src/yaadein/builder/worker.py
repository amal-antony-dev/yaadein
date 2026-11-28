"""Build worker: a separate process that turns accepted concepts into gift packages.

    uv run python -m yaadein.builder.worker

Scale it by running more of these. Two workers never run the same build at once (each build has a claim, renewed
by a heartbeat together with the job's lease); a crashed worker stops renewing,
so within minutes its job is claimed again and the build resumes at its first unfinished step.
"""

import asyncio
import logging

import asyncpg

from yaadein.builder import orchestrator
from yaadein.builder.orchestrator import BUILD
from yaadein.builder.state import BuildState
from yaadein.core import bus, harness
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q

log = logging.getLogger(__name__)
LEASE_SECONDS = orchestrator.CLAIM_SECONDS   # short: a running build's heartbeat keeps renewing it


async def handle_build(job: asyncpg.Record) -> None:
    async with harness.collecting(job["gift_id"]):
        payload = job["payload"]
        async with db.acquire() as conn, conn.transaction():
            if "build_id" in payload:
                row = await conn.fetchrow(Q.get_build, payload["build_id"])
            else:
                row = await orchestrator.start(conn, job["gift_id"], payload["concept_id"])
        if row is not None:
            await orchestrator.run(row["id"], job=(job["id"], job["locked_by"]))
        harness.confirm()


async def handle_failed(job: asyncpg.Record) -> None:
    """The job gave up after its retries (an unexpected error each time): fail the build and tell the sender."""
    async with harness.collecting(job["gift_id"]):
        row = await db.fetchrow(Q.active_build, job["gift_id"])
        if row is not None and row["status"] == "running":
            ctx = orchestrator.StepContext(row["id"], BuildState.model_validate(row["state"]))
            await orchestrator.fail(ctx, f"job gave up after {job['attempts']} attempts: {(job['last_error'] or '')[:200]}")


def worker(concurrency: int = 2) -> bus.Worker:
    return bus.Worker(kinds={BUILD: handle_build}, on_failed=handle_failed, concurrency=concurrency,
                      lease_seconds=LEASE_SECONDS)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    asyncio.run(worker().run())
