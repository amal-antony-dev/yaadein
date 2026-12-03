"""The curator's commands: see yaadein/curator/__init__.py."""

import argparse
import asyncio
import sys

from yaadein import curator as C
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q


async def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="curator")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("propose")
    sub.add_parser("list")
    sh = sub.add_parser("show")
    sh.add_argument("id", type=int)
    ap_ = sub.add_parser("approve")
    ap_.add_argument("id", type=int)
    ap_.add_argument("--name")
    ap_.add_argument("--version-of")
    sub.add_parser("stable")
    pr = sub.add_parser("promote")
    pr.add_argument("ref")
    sub.add_parser("prune")
    dp = sub.add_parser("deprecate")
    dp.add_argument("ref")
    rj = sub.add_parser("reject")
    rj.add_argument("id", type=int)
    rj.add_argument("reason", nargs="?")
    a = ap.parse_args(argv)
    await db.open_pool()
    try:
        if a.cmd == "propose":
            ids = await C.propose()
            print(f"{len(ids)} new proposal(s): {ids}")
        elif a.cmd == "list":
            for p in await db.fetch(Q.list_proposals, "pending"):
                flags = ", ".join(c["rule"] for c in p["checks"]) or "no findings"
                print(f"{p['id']:>4}  {p['kind']:<5} {p['name']:<28} judge {p['judge'].get('score')}/5  [{flags}]")
        elif a.cmd == "show":
            p = next((x for x in await db.fetch(Q.list_proposals, "pending") if x["id"] == a.id), None) \
                or await db.fetchrow(Q.get_proposal, a.id)
            if p is None:
                sys.exit(f"no proposal {a.id}")
            print(f"{p['kind']} {p['name']} ({p['status']})\ncard: {p['card']}")
            print(f"closest kit component: {p['similar_to']} ({(p['similarity'] or 0):.2f})")
            for c in p["checks"]:
                print(f"- {c['rule']}: {c['message']}")
            row = await db.fetchrow("SELECT * FROM author_attempts WHERE id = $1", p["attempt_id"])
            print("judge:", C.dumps(row["judge"]))
            for path in C.screenshots(row):
                print("screenshot:", path)
        elif a.cmd == "approve":
            print("approved:", await C.approve(a.id, a.name, a.version_of))
        elif a.cmd == "stable":
            rows = await C.stable_ready()
            print("\n".join(f"{r['ref']}  ({r['verified_uses']} verified uses)" for r in rows)
                  or f"no candidate has {C.STABLE_USES} verified uses yet")
        elif a.cmd == "promote":
            await C.promote(a.ref)
            print("stable:", a.ref)
        elif a.cmd == "prune":
            rows = await C.prune_candidates()
            print("\n".join(f"{ref}  ({why})" for ref, why in rows) or "nothing to retire")
        elif a.cmd == "deprecate":
            await C.deprecate(a.ref)
            print("deprecated:", a.ref)
        elif a.cmd == "reject":
            await C.reject(a.id, a.reason)
            print("rejected")
    except C.CuratorError as e:
        sys.exit(str(e))
    finally:
        await db.close_pool()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
