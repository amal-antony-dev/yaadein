"""uv run python -m yaadein.retrieval sync    load library/kit into kit_components (embedding changed cards)"""

import asyncio
import sys

from yaadein import retrieval
from yaadein.core.db import pool as db


async def main(args: list[str]) -> None:
    if args[:1] != ["sync"]:
        sys.exit(__doc__)
    await db.open_pool()
    try:
        print(f"kit synced: {await retrieval.sync_seed()} component(s) (re)embedded")
    finally:
        await db.close_pool()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
