"""Thin adapter over model providers (Gemini, Groq, later others).

    result = await complete_json(model, system, messages, Schema)   # -> LLMResult(raw JSON text, seconds)

The provider is chosen by model name: "gemini-*" -> Gemini, anything else -> Groq. Gemini gets the schema natively;
Groq gets JSON mode and we validate. Callers own their own retry-on-bad-content loops.

Rate limits: a per-model limiter keeps calls under the provider's requests/minute (settings.llm_rpm). If no slot
frees up within settings.llm_max_wait seconds we raise LLMBusy at once, rather than letting requests pile up for
minutes. A 429/503 that still happens is retried briefly (BACKOFF), then reported as LLMBusy too.
The limiter is per process; several API processes would need a shared limiter (later).
"""

import asyncio
import logging
import time
from collections import deque
from dataclasses import dataclass
from functools import lru_cache

from google import genai
from google.genai import types
from groq import AsyncGroq
from groq import APIStatusError as GroqStatusError
from pydantic import BaseModel

from yaadein.core.config import settings

log = logging.getLogger(__name__)
BACKOFF = (5, 15)   # seconds between retries after a 429/503
GROQ_REASONING = {"openai/gpt-oss-120b": "low", "openai/gpt-oss-20b": "low"}  # others: "none"


class LLMError(Exception):
    pass


class LLMBusy(LLMError):
    """The provider's rate limit is reached; the caller should ask the user to try again shortly."""


class _RateLimiter:
    """Sliding one-minute window of call start times."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.calls: deque[float] = deque()
        self.lock = asyncio.Lock()

    async def acquire(self, max_wait: float) -> None:
        deadline = time.monotonic() + max_wait
        while True:
            async with self.lock:
                now = time.monotonic()
                while self.calls and now - self.calls[0] >= 60:
                    self.calls.popleft()
                if len(self.calls) < self.per_minute:
                    self.calls.append(now)
                    return
                free_at = self.calls[0] + 60
            if free_at > deadline:
                raise LLMBusy("rate limit reached")
            await asyncio.sleep(free_at - time.monotonic())


_limiters: dict[str, _RateLimiter] = {}


def _limiter(model: str) -> _RateLimiter:
    if model not in _limiters:
        _limiters[model] = _RateLimiter(settings().llm_rpm)
    return _limiters[model]


@dataclass
class LLMResult:
    raw: str
    seconds: float


@lru_cache
def _gemini() -> genai.Client:
    return genai.Client(api_key=settings().gemini_api_key or None)


@lru_cache
def _groq() -> AsyncGroq:
    return AsyncGroq(api_key=settings().groq_api_key or None)


async def complete_json(model: str, system: str, messages: list[dict], schema: type[BaseModel],
                        temperature: float = 0.7, max_wait: float | None = None) -> LLMResult:
    """One model call returning raw JSON text. messages: [{"role": "user"|"assistant", "content": str}].
    max_wait: how long to wait for a rate-limit slot (default settings.llm_max_wait; background workers can wait longer)."""
    t0 = time.monotonic()
    for wait in (*BACKOFF, None):
        await _limiter(model).acquire(settings().llm_max_wait if max_wait is None else max_wait)
        try:
            raw = await (_call_gemini if model.startswith("gemini") else _call_groq)(
                model, system, messages, schema, temperature)
            return LLMResult(raw=raw, seconds=time.monotonic() - t0)
        except (genai.errors.APIError, GroqStatusError) as e:
            code = getattr(e, "code", None) or getattr(e, "status_code", None)
            if code not in (429, 503):
                raise LLMError(f"{model}: {e}") from e
            if wait is None:
                raise LLMBusy(f"{model}: still {code} after retries") from e
            log.warning("%s returned %s; retrying in %ss", model, code, wait)
            await asyncio.sleep(wait)
    raise LLMError("unreachable")


async def _call_gemini(model, system, messages, schema, temperature) -> str:
    contents = [types.Content(role="model" if m["role"] == "assistant" else "user",
                              parts=[types.Part(text=m["content"])]) for m in messages]
    cfg = types.GenerateContentConfig(system_instruction=system, temperature=temperature,
                                      response_mime_type="application/json", response_schema=schema)
    r = await _gemini().aio.models.generate_content(model=model, contents=contents, config=cfg)
    if not r.text:
        raise LLMError(f"{model}: empty response")
    return r.text


async def _call_groq(model, system, messages, schema, temperature) -> str:
    r = await _groq().chat.completions.create(
        model=model, temperature=temperature, response_format={"type": "json_object"},
        reasoning_effort=GROQ_REASONING.get(model, "none"),
        messages=[{"role": "system", "content": system}, *messages])
    return r.choices[0].message.content
