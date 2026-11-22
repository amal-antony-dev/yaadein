"""asyncpg connection pool. JSON/JSONB columns are decoded to Python objects automatically.

Use acquire() (or the fetch helpers) rather than pool().acquire(): it gives up after ACQUIRE_TIMEOUT seconds with
DBBusy, so a saturated pool fails fast with a clear error instead of making requests hang.
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

from yaadein.core.config import settings

ACQUIRE_TIMEOUT = 5.0
_pool: asyncpg.Pool | None = None


class DBBusy(Exception):
    """No database connection became free in time."""


async def _init_connection(conn: asyncpg.Connection) -> None:
    for t in ("json", "jsonb"):
        await conn.set_type_codec(t, encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def open_pool(dsn: str | None = None) -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(dsn or settings().database_url, min_size=1, max_size=10,
                                          init=_init_connection)
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("database pool not open; call open_pool() at startup")
    return _pool


@asynccontextmanager
async def acquire() -> AsyncIterator[asyncpg.Connection]:
    try:
        conn = await pool().acquire(timeout=ACQUIRE_TIMEOUT)
    except TimeoutError:
        raise DBBusy("no database connection available") from None
    try:
        yield conn
    finally:
        await pool().release(conn)


async def fetch(sql: str, *args) -> list[asyncpg.Record]:
    async with acquire() as conn:
        return await conn.fetch(sql, *args)


async def fetchrow(sql: str, *args) -> asyncpg.Record | None:
    async with acquire() as conn:
        return await conn.fetchrow(sql, *args)


async def fetchval(sql: str, *args):
    async with acquire() as conn:
        return await conn.fetchval(sql, *args)


async def execute(sql: str, *args) -> str:
    async with acquire() as conn:
        return await conn.execute(sql, *args)
