"""The build orchestrator (M3a slice 1) with fake steps: steps run in order over one saved state, a crashed build
resumes where it stopped, a missing component pauses it, budgets stop it gently, repairs carry the precise issues,
parallel pieces are capped and independent, and one build per concept, one runner per build."""

import asyncio
import json

import pytest

from yaadein.builder import orchestrator as O
from yaadein.builder import texts, worker
from yaadein.builder.state import STEPS, BuildState, ComponentBrief, ComponentState, Issue
from yaadein.core import bus
from yaadein.core.db.repo import Q


@pytest.fixture
async def accepted(database):
    async with database.acquire() as conn:
        gift_id = await conn.fetchval(Q.create_gift, "hash", {})
        concept = await conn.fetchrow(Q.insert_concept, gift_id, 1, 0, 1, None, "journey", {"title": "A fictional idea"},
                                      {}, None, "accepted")
    return gift_id, concept["id"]


async def _new_build(database, accepted) -> int:
    async with database.acquire() as conn:
        return (await O.start(conn, *accepted))["id"]


def _fake_steps(calls: list[str], **override) -> dict:
    async def step(ctx: O.StepContext, name: str) -> None:
        calls.append(name)
        if name == "design":
            ctx.state.design = {"signature": 2}
    handlers = {s: (lambda ctx, s=s: step(ctx, s)) for s in STEPS}
    handlers.update(override)
    return handlers


async def _events(database, gift_id) -> list[tuple[str, dict]]:
    rows = await database.fetch("SELECT type, data FROM events WHERE gift_id = $1 ORDER BY seq", gift_id)
    return [(r["type"], r["data"]) for r in rows]


async def test_every_step_runs_in_order_over_one_saved_state(database, accepted):
    build_id = await _new_build(database, accepted)
    calls = []
    assert await O.run(build_id, _fake_steps(calls)) == "ready"
    assert calls == list(STEPS)
    row = await database.fetchrow(Q.get_build, build_id)
    assert row["status"] == "ready" and row["step"] == "preview"
    assert BuildState.model_validate(row["state"]).design == {"signature": 2}
    events = await _events(database, accepted[0])
    assert [d["step"] for t, d in events if t == "build.progress"] == list(STEPS)
    assert events[-1] == ("build.ready", {"text": texts.READY})


async def test_a_crashed_build_resumes_at_the_first_unfinished_step(database, accepted):
    build_id = await _new_build(database, accepted)
    calls = []

    async def crash(ctx):
        raise RuntimeError("worker died")
    with pytest.raises(RuntimeError):
        await O.run(build_id, _fake_steps(calls, script=crash))
    row = await database.fetchrow(Q.get_build, build_id)
    assert row["status"] == "running" and row["step"] == "script"      # design, match, components are saved

    calls.clear()
    assert await O.run(build_id, _fake_steps(calls)) == "ready"
    assert calls == ["script", "texts", "verify", "package"]           # nothing done twice


async def test_a_missing_component_pauses_and_resume_carries_on(database, accepted):
    build_id = await _new_build(database, accepted)

    async def needs_kolam(ctx):
        ctx.state.components["kolam"] = ComponentState(brief=ComponentBrief(id="kolam", kind="prop", what="a kolam"))
        if ctx.state.components["kolam"].status != "done":
            raise O.Pause("1 component to build by hand: kolam")
    assert await O.run(build_id, _fake_steps([], build_components=needs_kolam)) == "needs_component"
    row = await database.fetchrow(Q.get_build, build_id)
    assert row["reason"] == "1 component to build by hand: kolam" and row["step"] == "build_components"
    assert (await _events(database, accepted[0]))[-1] == ("build.waiting", {"text": texts.WAITING})
    assert await O.run(build_id, _fake_steps([])) is None              # waiting builds don't run

    assert await O.resume(build_id) is True
    assert await O.resume(build_id) is False                           # only a waiting build can be resumed
    job = await database.fetchrow("SELECT * FROM jobs WHERE gift_id = $1 AND kind = 'build'", accepted[0])
    assert job["payload"] == {"concept_id": accepted[1], "build_id": build_id}
    calls = []
    assert await O.run(build_id, _fake_steps(calls)) == "ready"
    assert calls[0] == "build_components"


async def test_over_budget_stops_the_build_gently(database, accepted):
    build_id = await _new_build(database, accepted)

    async def greedy(ctx):
        await ctx.spend(O.Made(output={}, tokens=500_000))
    assert await O.run(build_id, _fake_steps([], design=greedy)) == "failed"
    row = await database.fetchrow(Q.get_build, build_id)
    assert row["reason"].startswith("over budget: tokens")
    assert (await _events(database, accepted[0]))[-1] == ("build.failed", {"message": texts.FAILED})


async def test_repairs_carry_the_precise_issues_then_give_up(database, accepted):
    build_id = await _new_build(database, accepted)
    ctx = O.StepContext(build_id, BuildState(gift_id=accepted[0], concept_id=accepted[1]))
    seen = []

    async def produce(issues):
        seen.append([i.rule for i in issues])
        return O.Made(output={"ok": len(seen) == 2}, model="fake", tokens=10)
    check = lambda out: [] if out["ok"] else [Issue(path="scenes[0]", rule="unknown_anchor", message="no such anchor")]
    assert await O.attempt(ctx, "script", "0", produce, check) == {"ok": True}
    assert seen == [[], ["unknown_anchor"]]
    steps = await database.fetch(Q.list_build_steps, build_id)
    assert [(s["attempt"], s["ok"]) for s in steps] == [(1, False), (2, True)]
    assert json.loads(json.dumps(steps[0]["issues"]))[0]["rule"] == "unknown_anchor"
    assert ctx.state.budget.calls == 2 and ctx.state.budget.tokens == 20

    async def never(issues):
        return O.Made(output={"ok": False})
    with pytest.raises(O.StepFailed) as e:
        await O.attempt(ctx, "script", "1", never, check)
    assert e.value.issues[0].rule == "unknown_anchor"
    assert len(await database.fetch(Q.list_build_steps, build_id)) == 2 + 1 + O.MAX_REPAIRS


async def test_parallel_pieces_are_capped_and_independent(database, accepted):
    build_id = await _new_build(database, accepted)
    ctx = O.StepContext(build_id, BuildState(gift_id=accepted[0], concept_id=accepted[1]))
    running, most = 0, 0

    async def build_one(name):
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.02)
        running -= 1
        if name == "c":
            raise RuntimeError("this one failed")
        await ctx.apply(lambda s: s.components.__setitem__(
            name, ComponentState(brief=ComponentBrief(id=name, kind="prop", what=name), status="done")))
    errors = await O.run_parallel("abcde", build_one)
    assert most == O.MAX_PARALLEL and len(errors) == 1
    saved = BuildState.model_validate((await database.fetchrow(Q.get_build, build_id))["state"])
    assert sorted(saved.components) == ["a", "b", "d", "e"]


async def test_only_one_runner_per_build(database, accepted):
    build_id = await _new_build(database, accepted)
    async with database.acquire() as other:
        await other.fetchval("SELECT pg_advisory_lock($1)", build_id)
        assert await O.run(build_id, _fake_steps([])) is None
        await other.fetchval("SELECT pg_advisory_unlock($1)", build_id)


async def test_one_build_per_accepted_concept(database, accepted):
    first = await _new_build(database, accepted)
    await O.run(first, _fake_steps([]))
    assert await _new_build(database, accepted) == first               # a retried job doesn't build twice
    async with database.acquire() as conn:
        again = (await O.start(conn, *accepted, fresh=True))["id"]     # the sender asked to try again
    assert again != first


async def test_steps_not_built_yet_stop_with_a_clear_reason(database, accepted):
    build_id = await _new_build(database, accepted)
    assert await O.run(build_id) == "failed"
    assert (await database.fetchrow(Q.get_build, build_id))["reason"] == "the design step isn't built yet"


async def test_the_worker_builds_from_the_accept_job(database, accepted, monkeypatch):
    calls = []
    monkeypatch.setattr(O, "default_steps", lambda: _fake_steps(calls))
    async with database.acquire() as conn:
        await bus.enqueue(conn, O.BUILD, accepted[0], {"concept_id": accepted[1]})
    await worker.worker().run_until_idle()
    assert calls == list(STEPS)
    assert (await database.fetchrow(Q.latest_build, accepted[0]))["status"] == "ready"


async def test_a_job_that_gives_up_fails_the_build(database, accepted):
    build_id = await _new_build(database, accepted)
    await worker.handle_failed({"gift_id": accepted[0], "attempts": 3, "last_error": "RuntimeError: boom"})
    row = await database.fetchrow(Q.get_build, build_id)
    assert row["status"] == "failed" and "gave up after 3 attempts" in row["reason"]
