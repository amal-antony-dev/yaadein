"""Model adapter: transient failures are retried, then reported as our own errors."""

import pytest

from yaadein.core import llm
from yaadein.concepts.schemas import Judgement


@pytest.fixture(autouse=True)
def fast_backoff(monkeypatch):
    monkeypatch.setattr(llm, "BACKOFF", (0, 0))


async def test_network_error_is_retried_then_succeeds(monkeypatch):
    calls = []

    async def flaky(*args):
        calls.append(1)
        if len(calls) == 1:
            raise ConnectionError("Server disconnected without sending a response.")
        return '{"inventions": []}', 42

    monkeypatch.setattr(llm, "_call_groq", flaky)
    result = await llm.complete_json("test-model", "sys", [{"role": "user", "content": "x"}], Judgement)
    assert result.raw == '{"inventions": []}' and len(calls) == 2


async def test_network_error_that_persists_becomes_llm_error(monkeypatch):
    async def down(*args):
        raise ConnectionError("Server disconnected")

    monkeypatch.setattr(llm, "_call_groq", down)
    with pytest.raises(llm.LLMError, match="network error after retries"):
        await llm.complete_json("test-model", "sys", [{"role": "user", "content": "x"}], Judgement)


async def test_limiter_waits_for_token_room_and_refuses_if_too_long():
    rl = llm._RateLimiter(per_minute=30, tokens_per_minute=8000)
    await rl.acquire(0.1, 6000)
    with pytest.raises(llm.LLMBusy):   # 6000 + 6000 > 8000 and the window won't free up within 0.1s
        await rl.acquire(0.1, 6000)


async def test_limiter_uses_actual_usage_once_reported():
    rl = llm._RateLimiter(per_minute=30, tokens_per_minute=8000)
    entry = await rl.acquire(0.1, 6000)
    llm._RateLimiter.settle(entry, 1500)   # the call was smaller than estimated
    await rl.acquire(0.1, 6000)            # now fits: 1500 + 6000 <= 8000


async def test_a_single_call_bigger_than_the_budget_still_runs_when_idle():
    rl = llm._RateLimiter(per_minute=30, tokens_per_minute=8000)
    await rl.acquire(0.1, 9000)   # would never fit otherwise; allowed when nothing else is in the window
