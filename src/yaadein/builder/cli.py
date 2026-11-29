"""Operator commands for builds (M3a: we build missing components by hand, then resume).

    uv run python -m yaadein.builder.cli status <gift_id>      the latest build: status, step, reason, components
    uv run python -m yaadein.builder.cli done <build_id> <name> <ref>   a component built by hand from its brief
    uv run python -m yaadein.builder.cli resume <build_id>     after building its components: run it again
"""

import argparse
import asyncio
import json

from yaadein.builder import orchestrator
from yaadein.builder.state import BuildState
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q


async def status(gift_id: str) -> None:
    row = await db.fetchrow(Q.latest_build, gift_id)
    if row is None:
        print("no build for this gift")
        return
    s = BuildState.model_validate(row["state"])
    print(f"build {row['id']}: {row['status']} at {row['step']}" + (f" ({row['reason']})" if row["reason"] else ""))
    b = s.budget
    print(f"  spent: {b.calls} calls, {b.tokens} tokens, {b.seconds:.0f}s")
    for cid, c in s.components.items():
        print(f"  component {cid}: {c.status}{' -> ' + c.ref if c.ref else ''}")
        if c.status in ("waiting", "by_hand"):
            print("    brief: " + json.dumps(c.brief.model_dump(exclude_defaults=True), ensure_ascii=False))


async def done(build_id: int, name: str, ref: str) -> None:
    """Record that a waiting component now exists in the kit (built by hand from its brief)."""
    from yaadein.core import kit
    kit.catalogue.cache_clear()
    if ref not in kit.catalogue():
        print(f"{ref} isn't in the kit yet (library/kit/<kind>/<name>/<version>/component.json)")
        return
    async with db.acquire() as conn, conn.transaction():
        row = await conn.fetchrow(Q.lock_build, build_id)
        if row is None or row["status"] != "needs_component":
            print("that build isn't waiting for components")
            return
        s = BuildState.model_validate(row["state"])
        if name not in s.components:
            print(f"no component '{name}' in this build: {sorted(s.components)}")
            return
        s.components[name].status, s.components[name].ref, s.components[name].findings = "done", ref, []
        await conn.execute(Q.save_build, build_id, s.model_dump(mode="json"), row["step"], row["status"], row["reason"], None)
    left = [n for n, c in s.components.items() if c.status != "done"]
    print(f"{name} -> {ref}. " + (f"Still to build: {', '.join(left)}" if left else "All built: run `resume`."))


async def main_async(a) -> None:
    await db.open_pool()
    try:
        if a.cmd == "status":
            await status(a.gift_id)
        elif a.cmd == "done":
            await done(a.build_id, a.name, a.ref)
        else:
            print("queued" if await orchestrator.resume(a.build_id) else "that build isn't waiting for components")
    finally:
        await db.close_pool()


def main() -> None:
    ap = argparse.ArgumentParser(prog="builder")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").add_argument("gift_id")
    sub.add_parser("resume").add_argument("build_id", type=int)
    d = sub.add_parser("done")
    d.add_argument("build_id", type=int)
    d.add_argument("name")
    d.add_argument("ref")
    asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    main()
