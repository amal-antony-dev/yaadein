"""The build orchestrator: code that runs a build's steps in order over the one build state (DESIGN.md §4.3).

    design → match → build_components → script → texts → verify → package → (ready: sender preview)

- The state is saved after every step (and after every parallel piece), so a crashed worker's build is picked up
  by another worker and resumes at the first unfinished step. Steps must be safe to run again.
- One runner per build: a Postgres advisory lock is held for the whole run.
- A step raises Pause (a component is missing: the build waits, status needs_component) or BuildFailed (status
  failed, the sender is told gently). Any other error is retried by the job queue, then the build fails.
- Budgets (calls, tokens, working time) are checked after every step and every model call.
- Every step, repair, pause and failure is a harness event: step names, rules and counts only, never content.

Step handlers live in builder/steps (one per slice); they get a StepContext and change only ctx.state.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, TypeVar

import asyncpg

from yaadein.builder import texts
from yaadein.builder.state import STEPS, BuildState, Issue, Status
from yaadein.core import harness
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q
from yaadein.core.events import add_event
from yaadein.core.schemas import events as E

log = logging.getLogger(__name__)
T = TypeVar("T")
MAX_REPAIRS = 2
MAX_PARALLEL = 3


class Pause(Exception):
    """The build can't go on yet (e.g. components to build by hand). `reason` is for us, in plain words."""


class BuildFailed(Exception):
    """The build gives up. `reason` is for us (no personal content); the sender gets a gentle message."""


class StepFailed(Exception):
    """A piece of work still breaks rules after its repairs. The step decides: simplify, or fail the build."""

    def __init__(self, step: str, key: str, issues: list[Issue]):
        super().__init__(f"{step}[{key}]: " + "; ".join(f"{i.rule}: {i.message}" for i in issues[:3]))
        self.step, self.key, self.issues = step, key, issues


@dataclass
class Made:
    """What one model call produced, for the record and the budget."""
    output: Any
    model: str | None = None
    tokens: int | None = None
    seconds: float = 0


@dataclass
class StepContext:
    build_id: int
    state: BuildState
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def save(self, status: Status = "running", reason: str | None = None) -> None:
        await db.execute(Q.save_build, self.build_id, self.state.model_dump(mode="json"), self.state.step, status, reason)

    async def spend(self, made: Made) -> None:
        b = self.state.budget
        b.calls += 1
        b.tokens += made.tokens or 0
        if (over := b.over()) is not None:
            raise BuildFailed(f"over budget: {over}")

    async def record(self, step: str, key: str, attempt: int, ok: bool, made: Made, issues: list[Issue]) -> None:
        output = made.output.model_dump(mode="json") if hasattr(made.output, "model_dump") else made.output
        await db.execute(Q.insert_build_step, self.build_id, step, key, attempt, ok, output,
                         [i.model_dump() for i in issues], made.model, made.tokens, made.seconds)

    async def event(self, type_: str, data: dict) -> None:
        async with db.acquire() as conn:
            await add_event(conn, self.state.gift_id, type_, data)

    async def apply(self, change: Callable[[BuildState], None]) -> None:
        """Apply one parallel piece's result to the state and save it, one piece at a time."""
        async with self.lock:
            change(self.state)
            await self.save()


StepHandler = Callable[[StepContext], Awaitable[None]]


# ---- helpers every step uses --------------------------------------------------------------------------------------

async def attempt(ctx: StepContext, step: str, key: str, produce: Callable[[list[Issue]], Awaitable[Made]],
                  check: Callable[[Any], list[Issue]], max_repairs: int = MAX_REPAIRS) -> Any:
    """Make a piece, check it, and repair it with the precise issues, at most max_repairs times.
    produce(issues) gets [] the first time, then the issues to fix. Raises StepFailed if it never passes."""
    issues: list[Issue] = []
    for n in range(1, max_repairs + 2):
        made = await produce(issues)
        await ctx.spend(made)
        issues = check(made.output)
        await ctx.record(step, key, n, not issues, made, issues)
        if not issues:
            if n > 1:
                harness.record("builder", "repaired", rule=step, attempts=n)
            return made.output
        harness.record("builder", "repair", rule=issues[0].rule, step=step, attempt=n, issues=len(issues))
    raise StepFailed(step, key, issues)


async def run_parallel(items: Iterable[T], work: Callable[[T], Awaitable[None]], limit: int = MAX_PARALLEL) -> list[BaseException]:
    """Run independent pieces at once, at most `limit` together. One failure doesn't stop the others; the errors
    come back for the step to deal with (Pause and BuildFailed included)."""
    gate = asyncio.Semaphore(limit)

    async def one(item: T) -> None:
        async with gate:
            await work(item)

    results = await asyncio.gather(*(one(i) for i in items), return_exceptions=True)
    return [r for r in results if isinstance(r, BaseException)]


# ---- running a build ----------------------------------------------------------------------------------------------

def default_steps() -> dict[str, StepHandler]:
    from yaadein.builder.steps import STEP_HANDLERS
    return STEP_HANDLERS


async def start(conn: asyncpg.Connection, gift_id, concept_id: int, fresh: bool = False) -> asyncpg.Record:
    """The build for this accepted concept: the one in progress, the last one for this concept (a retried job
    must not build twice), or a new one. fresh=True starts again after a failed build (the sender asked)."""
    active = await conn.fetchrow(Q.active_build, gift_id)
    if active is not None:
        return active
    latest = await conn.fetchrow(Q.latest_build, gift_id)
    if latest is not None and latest["concept_id"] == concept_id and not fresh:
        return latest
    state = BuildState(gift_id=gift_id, concept_id=concept_id)
    return await conn.fetchrow(Q.insert_build, gift_id, concept_id, state.step, state.model_dump(mode="json"))


async def run(build_id: int, steps: dict[str, StepHandler] | None = None) -> Status | None:
    """Run (or resume) a build until it is ready, waits or fails. Returns the final status, or None if another
    worker is running it or it isn't running."""
    steps = steps or default_steps()
    async with db.acquire() as lock_conn:
        if not await lock_conn.fetchval("SELECT pg_try_advisory_lock($1)", build_id):
            log.info("build %s is being run by another worker", build_id)
            return None
        try:
            return await _run(build_id, steps)
        finally:
            await lock_conn.fetchval("SELECT pg_advisory_unlock($1)", build_id)


async def _run(build_id: int, steps: dict[str, StepHandler]) -> Status | None:
    row = await db.fetchrow(Q.get_build, build_id)
    if row is None or row["status"] != "running":
        return None
    ctx = StepContext(build_id, BuildState.model_validate(row["state"]))
    try:
        for step in STEPS[STEPS.index(ctx.state.step):] if ctx.state.step in STEPS else ():
            await ctx.event(E.BUILD_PROGRESS, {"step": step, "text": texts.PROGRESS[step]})
            t0 = time.monotonic()
            await steps[step](ctx)
            ctx.state.budget.seconds += time.monotonic() - t0
            harness.record("builder", "step", rule=step, seconds=round(time.monotonic() - t0, 1))
            if (over := ctx.state.budget.over()) is not None:
                raise BuildFailed(f"over budget: {over}")
            nxt = STEPS.index(step) + 1
            ctx.state.step = STEPS[nxt] if nxt < len(STEPS) else "preview"
            await ctx.save()
    except Pause as p:
        await ctx.save("needs_component", str(p))
        harness.record("builder", "paused", rule="needs_component",
                       components=sum(c.status not in ("done",) for c in ctx.state.components.values()))
        await ctx.event(E.BUILD_WAITING, {"text": texts.WAITING})
        return "needs_component"
    except BuildFailed as f:
        await fail(ctx, str(f))
        return "failed"
    await ctx.save("ready")
    harness.record("builder", "ready", calls=ctx.state.budget.calls, tokens=ctx.state.budget.tokens,
                   seconds=round(ctx.state.budget.seconds))
    await ctx.event(E.BUILD_READY, {"text": texts.READY})
    return "ready"


async def fail(ctx: StepContext, reason: str) -> None:
    log.warning("build %s failed: %s", ctx.build_id, reason)
    await ctx.save("failed", reason)
    harness.record("builder", "failed", rule=reason.split(":")[0][:60], step=ctx.state.step)
    await ctx.event(E.BUILD_FAILED, {"message": texts.FAILED})


async def resume(build_id: int) -> bool:
    """After a pause (components built by hand): mark it running again and queue it. False if it wasn't waiting."""
    from yaadein.core import bus
    async with db.acquire() as conn, conn.transaction():
        row = await conn.fetchrow(Q.lock_build, build_id)
        if row is None or row["status"] != "needs_component":
            return False
        await conn.execute(Q.save_build, build_id, row["state"], row["step"], "running", None)
        await bus.enqueue(conn, BUILD, row["gift_id"], {"concept_id": row["concept_id"], "build_id": build_id})
    return True


BUILD = "build"   # the job kind (queued when the sender accepts a concept)
