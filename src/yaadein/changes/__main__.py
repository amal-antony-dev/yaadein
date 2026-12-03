"""The change protocol's commands: see yaadein/changes/__init__.py."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from yaadein import changes as C
from yaadein.core.db import pool as db


async def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="changes")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("propose")
    p.add_argument("component", choices=C.COMPONENTS)
    p.add_argument("target")
    p.add_argument("hypothesis")
    p.add_argument("change_file", type=Path)
    m = sub.add_parser("measure")
    m.add_argument("change", help="a change id, or 'baseline' for the unchanged harness")
    m.add_argument("split", choices=["practice", "held_out"])
    m.add_argument("objective", choices=sorted(C.OBJECTIVES))
    m.add_argument("values", type=float, nargs="+")
    m.add_argument("--run")
    g = sub.add_parser("gate")
    g.add_argument("id", type=int)
    d = sub.add_parser("decide")
    d.add_argument("id", type=int)
    d.add_argument("decision", choices=["accept", "reject", "revert"])
    d.add_argument("note", nargs="?")
    sub.add_parser("list")
    sub.add_parser("prune")
    a = ap.parse_args(argv)
    await db.open_pool()
    try:
        if a.cmd == "propose":
            print("proposed:", await C.propose(a.component, a.target, a.hypothesis, a.change_file.read_text()))
        elif a.cmd == "measure":
            await C.measure(None if a.change == "baseline" else int(a.change), a.split, a.objective, a.values, a.run)
            print("recorded")
        elif a.cmd == "gate":
            print(json.dumps(await C.gate(a.id), indent=1))
        elif a.cmd == "decide":
            await C.decide(a.id, a.decision, a.note)
            print("decided")
        elif a.cmd == "list":
            for r in await db.fetch("SELECT id, component, target, status, hypothesis FROM harness_changes ORDER BY id"):
                print(f"{r['id']:>4} {r['status']:<9} {r['component']:<9} {r['target']:<40} {r['hypothesis'][:60]}")
        elif a.cmd == "prune":
            rows = await C.prune_lessons()
            print("\n".join(f"{rule}: {why}" for rule, why in rows) or "no lesson to remove yet")
    except C.ChangeError as e:
        sys.exit(str(e))
    finally:
        await db.close_pool()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
