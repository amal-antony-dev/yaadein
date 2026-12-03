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
    assert events[-1] == ("build.ready", {"text": texts.READY, "preview": f"/gifts/{accepted[0]}/preview/"})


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
        await ctx.spend(O.Made(output={}, tokens=ctx.state.budget.max_tokens + 1))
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


async def _claim_as(database, build_id, owner, seconds):
    await database.execute("UPDATE builds SET locked_by = $2, locked_until = now() + make_interval(secs => $3) "
                           "WHERE id = $1", build_id, owner, float(seconds))


async def test_only_one_runner_per_build(database, accepted):
    build_id = await _new_build(database, accepted)
    await _claim_as(database, build_id, "other-worker", 120)      # a live claim: hands off
    assert await O.run(build_id, _fake_steps([])) is None
    assert (await database.fetchrow(Q.get_build, build_id))["locked_by"] == "other-worker"


async def test_a_dead_workers_build_is_taken_over_after_its_claim_expires(database, accepted):
    build_id = await _new_build(database, accepted)
    await _claim_as(database, build_id, "dead-worker", -1)        # it stopped renewing a while ago
    calls = []
    assert await O.run(build_id, _fake_steps(calls)) == "ready"
    row = await database.fetchrow(Q.get_build, build_id)
    assert calls == list(STEPS) and row["locked_by"] is None       # released when done


async def test_a_worker_that_lost_its_claim_cannot_save(database, accepted):
    """A frozen worker's claim expired and another worker took over: its next save is refused and it stops."""
    build_id = await _new_build(database, accepted)
    calls = []

    async def taken_over(ctx):
        await _claim_as(database, build_id, "new-owner", 120)
        ctx.state.design = {"from": "the old worker"}
    assert await O.run(build_id, _fake_steps(calls, design=taken_over)) is None
    row = await database.fetchrow(Q.get_build, build_id)
    assert row["step"] == "design" and row["state"]["design"] is None      # nothing of the old worker's was written
    assert row["locked_by"] == "new-owner"                                  # and it didn't release someone else's claim
    assert calls == []


async def test_the_heartbeat_keeps_claim_and_job_alive_and_stops_a_build_that_lost_its_claim(database, accepted,
                                                                                            monkeypatch):
    monkeypatch.setattr(O, "HEARTBEAT_SECONDS", 0.05)
    monkeypatch.setattr(O, "CLAIM_SECONDS", 2.0)
    build_id = await _new_build(database, accepted)
    async with database.acquire() as conn:
        await bus.enqueue(conn, O.BUILD, accepted[0], {"concept_id": accepted[1]})
    job = await database.fetchrow(Q.claim_job, [O.BUILD], "w1", 1.0)
    seen = {}

    async def slow(ctx):
        before = await database.fetchrow("SELECT locked_until FROM jobs WHERE id = $1", job["id"])
        await asyncio.sleep(0.3)
        seen["job_lease_renewed"] = (await database.fetchrow("SELECT locked_until FROM jobs WHERE id = $1",
                                                              job["id"]))["locked_until"] > before["locked_until"]
    assert await O.run(build_id, _fake_steps([], design=slow), job=(job["id"], "w1")) == "ready"
    assert seen == {"job_lease_renewed": True}

    # another worker takes the build over mid-step: the heartbeat notices and stops this run before it finishes
    build2 = (await database.fetchrow("INSERT INTO builds (gift_id, concept_id, step, state) "
                                       "SELECT gift_id, concept_id, 'design', state - 'design' FROM builds "
                                       "WHERE id = $1 RETURNING id", build_id))["id"]
    await database.execute("UPDATE builds SET status = 'running', state = jsonb_set(state, '{step}', '\"design\"') "
                           "WHERE id = $1", build2)
    finished = []

    async def stolen(ctx):
        await database.execute("UPDATE builds SET locked_by = 'thief' WHERE id = $1", build2)
        await asyncio.sleep(1)
        finished.append(True)
    assert await O.run(build2, _fake_steps([], design=stolen)) is None
    assert finished == []                                          # cancelled mid-step: no more spending


async def test_apply_is_all_or_nothing(database, accepted):
    build_id = await _new_build(database, accepted)
    await database.execute("UPDATE builds SET locked_by = 'me' WHERE id = $1", build_id)
    ctx = O.StepContext(build_id, BuildState(gift_id=accepted[0], concept_id=accepted[1]), owner="me")
    brief = ComponentBrief(id="a", kind="prop", what="a")

    def half_then_crash(s):
        s.components["a"] = ComponentState(brief=brief)
        raise KeyError("expected a different structure")
    with pytest.raises(KeyError):
        await ctx.apply(half_then_crash)
    assert ctx.state.components == {}                              # no half-applied change left behind

    def wrong_type(s):
        s.components["a"] = ComponentState(brief=brief)
        s.components["a"].status = "finished"                      # not an allowed status
    with pytest.raises(Exception):
        await ctx.apply(wrong_type)
    assert ctx.state.components == {}
    saved = await database.fetchrow(Q.get_build, build_id)
    BuildState.model_validate(saved["state"])                      # the database only ever holds a valid state


async def test_a_step_that_corrupts_the_state_fails_the_build_without_saving_it(database, accepted):
    build_id = await _new_build(database, accepted)

    async def corrupt(ctx):
        ctx.state.budget.calls = "lots"                            # not a number
    assert await O.run(build_id, _fake_steps([], design=corrupt)) == "failed"
    row = await database.fetchrow(Q.get_build, build_id)
    assert row["reason"].startswith("invalid build state at budget.calls")
    assert BuildState.model_validate(row["state"]).step == "design"   # the last good state, still resumable


async def test_one_build_per_accepted_concept(database, accepted):
    first = await _new_build(database, accepted)
    await O.run(first, _fake_steps([]))
    assert await _new_build(database, accepted) == first               # a retried job doesn't build twice
    async with database.acquire() as conn:
        again = (await O.start(conn, *accepted, fresh=True))["id"]     # the sender asked to try again
    assert again != first


async def test_a_step_not_built_yet_stops_the_build_with_a_clear_reason(database, accepted):
    from yaadein.builder.steps import _not_built
    build_id = await _new_build(database, accepted)

    async def done(ctx):
        pass
    steps = {s: done for s in STEPS} | {"texts": _not_built("texts")}
    assert await O.run(build_id, steps) == "failed"
    assert (await database.fetchrow(Q.get_build, build_id))["reason"] == "the texts step isn't built yet"


def test_every_step_is_built():
    assert not [s for s, h in O.default_steps().items() if "_not_built" in h.__qualname__]


async def test_a_stored_concept_that_is_not_valid_fails_the_build_at_once(database, accepted):
    build_id = await _new_build(database, accepted)               # the fixture's concept is only {"title": ...}
    assert await O.run(build_id) == "failed"
    assert "doesn't match its schema" in (await database.fetchrow(Q.get_build, build_id))["reason"]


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


async def test_a_late_heartbeat_keeps_a_claim_nobody_took(database, accepted):
    build_id = await _new_build(database, accepted)
    await database.execute("UPDATE builds SET locked_by = 'me', locked_until = now() - interval '1 minute' WHERE id = $1",
                           build_id)
    assert await database.fetchval(Q.renew_build_claim, build_id, "me", 180) == build_id
    await database.execute("UPDATE builds SET locked_by = 'other' WHERE id = $1", build_id)
    assert await database.fetchval(Q.renew_build_claim, build_id, "me", 180) is None


async def test_a_build_run_outside_the_worker_still_records_its_signals(database, accepted):
    """An eval or the CLI calls run() directly: its harness signals must not be lost (they were, once)."""
    from yaadein.core import harness
    build_id = await _new_build(database, accepted)

    async def noisy(ctx):
        harness.record("builder", "repair", rule="greeting", attempt=1)
    assert not harness.active()
    assert await O.run(build_id, _fake_steps([], texts=noisy)) == "ready"
    kinds = {(r["kind"], r["rule"]) for r in await database.fetch(
        "SELECT kind, rule FROM harness_events WHERE gift_id = $1", accepted[0])}
    assert ("repair", "greeting") in kinds and ("ready", None) in kinds
