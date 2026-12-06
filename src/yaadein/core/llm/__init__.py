"""Thin adapter over model providers (Gemini, Groq, later others).

    result = await complete_json(model, system, messages, Schema, max_tokens=2000)   # -> LLMResult

The provider is chosen by model name: "gemini-*" -> Gemini, anything else -> Groq. Gemini gets the schema natively.
Groq gets structured output (json_schema) where the model supports it, else JSON mode with the schema written into
the prompt; either way the caller validates. Callers own their own retry-on-bad-content loops.

Rate limits, per model, per process:
- requests/minute (settings.llm_rpm_by_model) and, where the provider limits it, tokens/minute
  (settings.llm_tpm_by_model). A call reserves its estimated size (input + max_tokens); the reservation is corrected
  to the real usage when the provider reports it.
- If no room frees up within max_wait seconds we raise LLMBusy at once instead of letting calls pile up.
- A 429/503 that still happens is retried briefly (BACKOFF), then reported as LLMBusy. Network failures are
  retried the same way, then reported as LLMError.
Several processes would need a shared limiter (later).
"""

import asyncio
import base64
import json
import logging
import time
from collections import deque
from dataclasses import dataclass
from functools import lru_cache

from google import genai
from google.genai import types
from groq import AsyncGroq, BadRequestError
from groq import APIStatusError as GroqStatusError
from pydantic import BaseModel

from yaadein.core import harness
from yaadein.core.config import settings

log = logging.getLogger(__name__)
BACKOFF = (5, 15)   # seconds between retries after a 429/503
GROQ_REASONING = {"openai/gpt-oss-120b": "low", "openai/gpt-oss-20b": "low"}  # others: "none"
CHARS_PER_TOKEN = 3.5   # rough estimate for reservations; corrected by the provider's usage report
_no_json_schema: set[str] = set()   # Groq models that rejected structured output; use JSON mode for them


class LLMError(Exception):
    pass


class LLMBusy(LLMError):
    """The provider's rate limit is reached; the caller should ask the user to try again shortly."""


class _RateLimiter:
    """Sliding one-minute window over calls: at most per_minute calls and (optionally) tokens_per_minute tokens."""

    def __init__(self, per_minute: int, tokens_per_minute: int | None = None):
        self.per_minute = per_minute
        self.tokens_per_minute = tokens_per_minute
        self.calls: deque[list] = deque()   # [start time, tokens]
        self.lock = asyncio.Lock()

    def _used_tokens(self) -> int:
        return sum(c[1] for c in self.calls)

    async def acquire(self, max_wait: float, tokens: int = 0) -> list:
        """Reserve one call of about `tokens` tokens. Returns the reservation (pass it to settle())."""
        deadline = time.monotonic() + max_wait
        while True:
            async with self.lock:
                now = time.monotonic()
                while self.calls and now - self.calls[0][0] >= 60:
                    self.calls.popleft()
                fits_tokens = (self.tokens_per_minute is None or not self.calls
                               or self._used_tokens() + tokens <= self.tokens_per_minute)
                if len(self.calls) < self.per_minute and fits_tokens:
                    entry = [now, tokens]
                    self.calls.append(entry)
                    return entry
                free_at = self.calls[0][0] + 60
            if free_at > deadline:
                raise LLMBusy("rate limit reached")
            await asyncio.sleep(max(0.05, free_at - time.monotonic()))

    @staticmethod
    def settle(entry: list, actual_tokens: int | None) -> None:
        if actual_tokens is not None:
            entry[1] = actual_tokens


_limiters: dict[str, _RateLimiter] = {}


def _limiter(model: str) -> _RateLimiter:
    if model not in _limiters:
        s = settings()
        _limiters[model] = _RateLimiter(s.llm_rpm_by_model.get(model, s.llm_rpm), s.llm_tpm_by_model.get(model))
    return _limiters[model]


@dataclass
class LLMResult:
    raw: str
    seconds: float
    tokens: int | None = None   # total tokens the provider reported (input + output)


@lru_cache
def _gemini() -> genai.Client:
    return genai.Client(api_key=settings().gemini_api_key or None)


@lru_cache
def _groq() -> AsyncGroq:
    return AsyncGroq(api_key=settings().groq_api_key or None)


IMAGE_TOKENS = 1300            # what one screenshot costs, roughly (for the rate limiter's estimate)


def estimate_tokens(system: str, messages: list[dict], max_tokens: int) -> int:
    chars = len(system) + sum(len(m["content"]) for m in messages)
    images = sum(len(m.get("images") or ()) for m in messages)
    return int(chars / CHARS_PER_TOKEN) + images * IMAGE_TOKENS + max_tokens


async def complete_json(model: str, system: str, messages: list[dict], schema: type[BaseModel],
                        temperature: float = 0.7, max_wait: float | None = None,
                        max_tokens: int = 2000) -> LLMResult:
    """One model call returning raw JSON text. messages: [{"role": "user"|"assistant", "content": str}]; a user
    message may also carry "images": [PNG or JPEG bytes] (vision models only).
    max_wait: how long to wait for rate-limit room (default settings.llm_max_wait; workers can wait longer).
    max_tokens: cap on the output (including any hidden reasoning); also what the limiter reserves for it."""
    t0 = time.monotonic()
    estimate = estimate_tokens(system, messages, max_tokens)
    for wait in (*BACKOFF, None):
        entry = await _limiter(model).acquire(settings().llm_max_wait if max_wait is None else max_wait, estimate)
        try:
            call = _call_gemini if model.startswith("gemini") else _call_groq
            raw, used = await call(model, system, messages, schema, temperature, max_tokens)
            _RateLimiter.settle(entry, used)
            return LLMResult(raw=raw, seconds=time.monotonic() - t0, tokens=used)
        except BadRequestError as e:
            # Groq sometimes produces output that fails its own JSON validation (e.g. reasoning used up the budget):
            # retry once; anything else that's a 400 is a real error
            if "json_validate_failed" not in str(e) or wait is None:
                raise LLMError(f"{model}: {e}") from e
            harness.record("llm", "invalid_json_retry", model=model)
            log.warning("%s returned invalid JSON; retrying", model)
        except (genai.errors.APIError, GroqStatusError) as e:
            code = getattr(e, "code", None) or getattr(e, "status_code", None)
            if code not in (429, 503):
                raise LLMError(f"{model}: {e}") from e
            harness.record("llm", "rate_limited" if code == 429 else "overloaded", model=model, gave_up=wait is None)
            if wait is None:
                raise LLMBusy(f"{model}: still {code} after retries") from e
            log.warning("%s returned %s; retrying in %ss", model, code, wait)
            await asyncio.sleep(wait)
        except LLMError:
            raise
        except (ValueError, TypeError) as e:   # the request itself is wrong (e.g. a schema the provider rejects):
            raise LLMError(f"{model}: request rejected: {e}") from e   # retrying can't help
        except Exception as e:   # network trouble (disconnects, timeouts, DNS ...): temporary, so retry
            harness.record("llm", "network_retry", rule=type(e).__name__, model=model, gave_up=wait is None)
            if wait is None:
                raise LLMError(f"{model}: network error after retries: {type(e).__name__}: {e}") from e
            log.warning("%s call failed (%s: %s); retrying in %ss", model, type(e).__name__, e, wait)
            await asyncio.sleep(wait)
    raise LLMError("unreachable")


def image_mime(img: bytes) -> str:
    """PNG renders (the judges) or JPEG photos (the photo reader)."""
    return "image/jpeg" if img[:3] == b"\xff\xd8\xff" else "image/png"


async def _call_gemini(model, system, messages, schema, temperature, max_tokens) -> tuple[str, int | None]:
    contents = [types.Content(role="model" if m["role"] == "assistant" else "user",
                              parts=[types.Part(text=m["content"]),
                                     *(types.Part.from_bytes(data=img, mime_type=image_mime(img)) for img in m.get("images") or ())])
                for m in messages]
    cfg = types.GenerateContentConfig(system_instruction=system, temperature=temperature,
                                      response_mime_type="application/json", response_schema=schema,
                                      max_output_tokens=max_tokens)
    r = await _gemini().aio.models.generate_content(model=model, contents=contents, config=cfg)
    if not r.text:
        raise LLMError(f"{model}: empty response")
    usage = getattr(r, "usage_metadata", None)
    return r.text, getattr(usage, "total_token_count", None)


async def _call_groq(model, system, messages, schema, temperature, max_tokens) -> tuple[str, int | None]:
    kwargs = dict(model=model, temperature=temperature, max_completion_tokens=max_tokens,
                  reasoning_effort=GROQ_REASONING.get(model, "none"))
    messages = [_groq_message(m) for m in messages]
    if model not in _no_json_schema:
        try:
            r = await _groq().chat.completions.create(
                **kwargs, messages=[{"role": "system", "content": system}, *messages],
                response_format={"type": "json_schema", "json_schema": {
                    "name": schema.__name__, "schema": schema.model_json_schema(), "strict": False}})
            return _groq_result(model, r)
        except BadRequestError as e:
            if "json_schema" not in str(e) and "response_format" not in str(e):
                raise
            log.info("%s doesn't support structured output; using JSON mode", model)
            _no_json_schema.add(model)
    shape = json.dumps(schema.model_json_schema(), separators=(",", ":"))
    r = await _groq().chat.completions.create(
        **kwargs, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": f"{system}\n\nReply with JSON matching this JSON Schema:\n{shape}"},
                  *messages])
    return _groq_result(model, r)


def _groq_message(m: dict) -> dict:
    if not m.get("images"):
        return {"role": m["role"], "content": m["content"]}
    return {"role": m["role"], "content": [{"type": "text", "text": m["content"]}, *(
        {"type": "image_url", "image_url": {"url": f"data:{image_mime(img)};base64," + base64.b64encode(img).decode()}}
        for img in m["images"])]}


def _groq_result(model, r) -> tuple[str, int | None]:
    content = r.choices[0].message.content
    if not content:
        raise LLMError(f"{model}: empty response (finish_reason={r.choices[0].finish_reason})")
    return content, getattr(r.usage, "total_tokens", None)
