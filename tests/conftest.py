"""Integration test setup: a real Postgres test database (yaadein_test) and the API in-process.

The interviewer model is replaced by a fake in tests that need it, so no external API is ever called.
"""

import os

TEST_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql:///yaadein_test")
os.environ["DATABASE_URL"] = TEST_DSN   # before anything reads settings

import asyncpg  # noqa: E402
import httpx  # noqa: E402
import pytest  # noqa: E402

from yaadein.core.config import settings  # noqa: E402
from yaadein.core.db import pool as db  # noqa: E402
from yaadein.core.db.migrate import migrate  # noqa: E402

settings.cache_clear()
_migrated = False


async def _ensure_database() -> None:
    global _migrated
    if _migrated:
        return
    name = TEST_DSN.rsplit("/", 1)[-1]
    admin = await asyncpg.connect(TEST_DSN.rsplit("/", 1)[0] + "/postgres")
    try:
        if not await admin.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", name):
            await admin.execute(f'CREATE DATABASE "{name}"')
    finally:
        await admin.close()
    await migrate(TEST_DSN)
    _migrated = True


@pytest.fixture
async def database():
    await _ensure_database()
    await db.open_pool(TEST_DSN)
    async with db.acquire() as conn:
        await conn.execute("TRUNCATE gifts, idempotency_keys, published_gifts, kit_components, author_attempts, kit_pair_stats, harness_changes, harness_measurements, harness_events CASCADE")
    yield db
    await db.close_pool()


@pytest.fixture
async def client(database):
    from yaadein.api.main import app
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test.local") as c:
        yield c


@pytest.fixture(autouse=True)
def no_network_sourcing(monkeypatch):
    """Tests never reach Poly Pizza (the .env may hold a real key): sourcing is faked where a test needs it."""
    monkeypatch.setattr(settings(), "polypizza_key", "")


@pytest.fixture(autouse=True)
def no_real_models(monkeypatch, request):
    """Tests never call a real model: any call a test hasn't faked (monkeypatching llm.complete_json) fails.
    test_llm tests complete_json itself (it fakes the providers underneath)."""
    from yaadein.core import llm
    if request.module.__name__ == "test_llm":
        return

    async def refuse(model, *a, **k):
        raise llm.LLMError(f"a test tried to call the real model {model}: fake it")
    monkeypatch.setattr(llm, "complete_json", refuse)
