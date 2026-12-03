"""The build orchestrator: code that runs a build's steps in order over the one build state (DESIGN.md §4.3).

    design → match → build_components → script → texts → verify → package → (ready: sender preview)

- The state is saved after every step (and after every parallel piece), so a crashed worker's build is picked up
  by another worker and resumes at the first unfinished step. Steps must be safe to run again.
- One runner per build: the worker claims the build (a conditional UPDATE, no connection held) and a heartbeat
  renews the claim, and the job's lease, every minute. A dead worker stops renewing, so its build is free again
  within CLAIM_SECONDS and its job is retried. Every save checks the claim: a worker that lost it stops at once.
- Every save validates the whole state first, so nothing invalid ever reaches the database; apply() changes a copy
  and swaps it in only when valid (all or nothing).
- A step raises Pause (a component is missing: the build waits, status needs_component) or BuildFailed (status
  failed, the sender is told gently). Any other error is retried by the job queue, then the build fails.
- Budgets (calls, tokens, working time) are checked after every step and every model call.
- Every step, repair, pause and failure is a harness event: step names, rules and counts only, never content.

Step handlers live in builder/steps (one per slice); they get a StepContext and change only ctx.state.
"""

import asyncio
import logging
import os
import socket
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, TypeVar

import asyncpg
from pydantic import ValidationError

from yaadein.builder import texts
from yaadein.builder.player_build import components_dir
from yaadein.builder.state import STEPS, BuildState, Issue, Status
from yaadein.core import kit, bus, harness
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q
from yaadein.core.events import add_event
from yaadein.core.schemas import events as E

log = logging.getLogger(__name__)
T = TypeVar("T")
MAX_REPAIRS = 2
MAX_PARALLEL = 3
CLAIM_SECONDS = 180.0       # a claim not renewed for this long is free for another worker
HEARTBEAT_SECONDS = 60.0    # how often a running build renews its claim (and its job's lease)
BUILD = "build"             # the job kind (queued when the sender accepts a concept)


class Pause(Exception):
    """The build can't go on yet (e.g. components to build by hand). `reason` is for us, in plain words."""


class BuildFailed(Exception):
    """The build gives up. `reason` is for us (no personal content); the sender gets a gentle message."""


class LostClaim(Exception):
    """Another worker took the build over (this one stopped renewing in time). Stop without saving anything."""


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
    owner: str | None = None                 # the claim this run holds; None = no claim (e.g. failing a dead job)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    _valid: dict | None = None               # the last state that passed validation (what's in the database)

    def __post_init__(self) -> None:
        self._valid = self.state.model_dump(mode="json")

    def check(self) -> dict:
        """The state as saved, if it is valid; BuildFailed (naming the bad field) if a step left it invalid."""
        data = self.state.model_dump(mode="json", warnings=False)
        try:
            BuildState.model_validate(data)
        except ValidationError as e:
            err = e.errors()[0]
            raise BuildFailed(f"invalid build state at {'.'.join(map(str, err['loc']))}: {err['msg']}") from None
        return data

    async def save(self, status: Status = "running", reason: str | None = None) -> None:
        """Validate the whole state, then write it, if this run still holds the build's claim."""
        try:
            data = self.check()
        except BuildFailed:
            if status != "failed":
                raise
            data = self._valid                  # failing: keep the last good state; the reason is what matters
        saved = await db.fetchval(Q.save_build, self.build_id, data, data["step"], status, reason, self.owner)
        if saved is None:
            raise LostClaim(f"build {self.build_id}: another worker holds the claim")
        self._valid = data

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
        """Apply one parallel piece's result and save it, one piece at a time, all or nothing: the change runs on a
        copy, and only a copy that passes validation replaces the state. A failing change leaves no trace."""
        async with self.lock:
            draft = self.state.model_copy(deep=True)
            change(draft)
            self.state = BuildState.model_validate(draft.model_dump(mode="json", warnings=False))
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
        issues = check(made.output)
        await ctx.record(step, key, n, not issues, made, issues)   # recorded first, so even an over-budget call is kept
        await ctx.spend(made)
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


async def run(build_id: int, steps: dict[str, StepHandler] | None = None, job: tuple[int, str] | None = None,
              owner: str | None = None) -> Status | None:
    """Run (or resume) a build until it is ready, waits or fails. Returns the final status, or None if another
    worker holds the build, it isn't running, or the claim was lost on the way.
    job=(job id, worker name): the job whose lease the heartbeat keeps alive while the build runs."""
    steps = steps or default_steps()
    owner = owner or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    claimed = await db.fetchrow(Q.claim_build, build_id, owner, CLAIM_SECONDS)
    if claimed is None:
        log.info("build %s is held by another worker", build_id)
        return None
    if harness.active():                       # the caller (the build worker) collects this build's signals
        return await _claimed(build_id, steps, job, owner)
    async with harness.collecting(claimed["gift_id"]):   # any other caller (an eval, the CLI): record them here
        result = await _claimed(build_id, steps, job, owner)
        harness.confirm()
        return result


async def _claimed(build_id: int, steps: dict[str, StepHandler], job: tuple[int, str] | None, owner: str) -> Status | None:
    work = asyncio.create_task(_run(build_id, steps, owner))
    lost = asyncio.Event()                     # set by the heartbeat when the claim is gone
    beat = asyncio.create_task(_heartbeat(build_id, owner, job, work, lost))
    try:
        return await work
    except (LostClaim, asyncio.CancelledError) as e:
        if isinstance(e, asyncio.CancelledError) and not lost.is_set():
            raise                              # the worker itself is stopping: not ours to swallow
        log.warning("build %s: claim lost to another worker; stopped", build_id)
        harness.record("builder", "claim_lost")
        return None
    finally:
        beat.cancel()
        await db.execute(Q.release_build_claim, build_id, owner)


async def _heartbeat(build_id: int, owner: str, job: tuple[int, str] | None, work: asyncio.Task,
                     lost: asyncio.Event) -> None:
    """Every HEARTBEAT_SECONDS: renew the build's claim and the job's lease. If the claim is gone (another worker
    took over after we failed to renew in time), stop the build at once rather than spend more on it."""
    while True:
        t0 = time.monotonic()
        await asyncio.sleep(HEARTBEAT_SECONDS)
        late = time.monotonic() - t0 - HEARTBEAT_SECONDS
        if late > HEARTBEAT_SECONDS / 2:           # the loop was starved: worth knowing (the claim survives it now)
            log.warning("build %s: heartbeat %.0fs late", build_id, late)
            harness.record("builder", "heartbeat_late", seconds=round(late))
        try:
            if await db.fetchval(Q.renew_build_claim, build_id, owner, CLAIM_SECONDS) is None:
                lost.set()
                work.cancel()
                return
            if job is not None:
                await db.fetchval(Q.renew_job_lease, job[0], job[1], CLAIM_SECONDS)
        except Exception:   # a missed beat is fine (the claim outlasts a few); the next one tries again
            log.exception("build %s: heartbeat failed", build_id)


async def _run(build_id: int, steps: dict[str, StepHandler], owner: str) -> Status | None:
    row = await db.fetchrow(Q.get_build, build_id)
    if row is None or row["status"] != "running":
        return None
    ctx = StepContext(build_id, BuildState.model_validate(row["state"]), owner)
    try:
        for step in STEPS[STEPS.index(ctx.state.step):] if ctx.state.step in STEPS else ():
            await ctx.event(E.BUILD_PROGRESS, {"step": step, "text": texts.PROGRESS[step]})
            t0 = time.monotonic()
            kit.use_gift_components(components_dir(build_id))   # the Author's components, as built so far
            await steps[step](ctx)
            ctx.check()                         # before anything reads what the step left behind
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
    await ctx.event(E.BUILD_READY, {"text": texts.READY, "preview": f"/gifts/{ctx.state.gift_id}/preview/"})
    return "ready"


async def fail(ctx: StepContext, reason: str) -> None:
    log.warning("build %s failed: %s", ctx.build_id, reason)
    await ctx.save("failed", reason)
    harness.record("builder", "failed", rule=reason.split(":")[0][:60], step=ctx.state.step)
    await ctx.event(E.BUILD_FAILED, {"message": texts.FAILED})


async def resume(build_id: int) -> bool:
    """After a pause (components built by hand): mark it running again and queue it. False if it wasn't waiting."""
    async with db.acquire() as conn, conn.transaction():
        row = await conn.fetchrow(Q.lock_build, build_id)
        if row is None or row["status"] != "needs_component":
            return False
        await conn.execute(Q.save_build, build_id, row["state"], row["step"], "running", None, None)
        await bus.enqueue(conn, BUILD, row["gift_id"], {"concept_id": row["concept_id"], "build_id": build_id})
    return True