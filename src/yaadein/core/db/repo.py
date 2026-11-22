"""Named plain-SQL queries.

Each file in queries/ holds queries like:

    -- name: load_gift_for_update
    SELECT ... WHERE id = $1 FOR UPDATE;

and Q.load_gift_for_update returns that SQL string. Run them with asyncpg directly (fetch/fetchrow/execute).
"""

import re
from pathlib import Path

QUERIES_DIR = Path(__file__).parent / "queries"
_HEADER = re.compile(r"^--\s*name:\s*(\w+)\s*$", re.MULTILINE)


class _Queries:
    def __init__(self, directory: Path):
        self._sql: dict[str, str] = {}
        for path in sorted(directory.glob("*.sql")):
            parts = _HEADER.split(path.read_text())
            for name, body in zip(parts[1::2], parts[2::2]):
                if name in self._sql:
                    raise ValueError(f"duplicate query name {name!r} in {path.name}")
                self._sql[name] = body.strip()

    def __getattr__(self, name: str) -> str:
        try:
            return self._sql[name]
        except KeyError:
            raise AttributeError(f"no query named {name!r}") from None


Q = _Queries(QUERIES_DIR)
