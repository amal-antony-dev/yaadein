"""Operator commands for builds (M3a: we build missing components by hand, then resume).

    uv run python -m yaadein.builder.cli status <gift_id>      the latest build: status, step, reason, components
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


async def main_async(a) -> None:
    await db.open_pool()
    try:
        if a.cmd == "status":
            await status(a.gift_id)
        else:
            print("queued" if await orchestrator.resume(a.build_id) else "that build isn't waiting for components")
    finally:
        await db.close_pool()


def main() -> None:
    ap = argparse.ArgumentParser(prog="builder")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").add_argument("gift_id")
    sub.add_parser("resume").add_argument("build_id", type=int)
    asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    main()
