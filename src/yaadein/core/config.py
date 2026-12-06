"""Settings from the environment (and the project's .env file)."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str = "postgresql:///yaadein"   # local socket, current user
    gemini_api_key: str = ""
    groq_api_key: str = ""
    polypizza_key: str = ""                        # kit-building only (core/polypizza.py), never at gift runtime
    models: dict[str, list[str]] = {}             # role -> models, overriding the per-role settings (core/models.py)
    photo_suggestions: bool = True                 # a vision model suggests each photo's caption (intake/vision.py)
    safety_check: bool = True                      # check texts senders edit (core/safety.py); off only for test servers
    visual_fit_check: bool = False                 # render each "fits" prop and let the vision judge confirm it (M4)
    retrieval_learning: bool = False               # ranking uses outcomes (retrieval/learning.py); on only after evals
    author_sources_models: bool = True             # the Author may get Poly Pizza models (builder/sourcer.py); needs the key
    gemini_model: str = "gemini-3.1-flash-lite"   # interviewer (locked 2026-11-22)
    # Concept stage on Groq's free tier (2026-11-23, English only for now). Each role uses a DIFFERENT model so
    # each gets its own free limits (8K tokens/min, 200K tokens/day per model). Switch to paid models here later.
    concept_model: str = "openai/gpt-oss-120b"     # generates and refines concepts
    judge_model: str = "openai/gpt-oss-20b"        # faithfulness judge; "" = same as concept_model
    planner_model: str = "qwen/qwen3.8-27b"        # plans the round's 3 concepts; "" = same as concept_model
    # The builder's Director (M3a): one design call is ~10K tokens, more than Groq's free 8K tokens/minute, so it
    # runs on Gemini; the fallback is tried when the first can't produce a valid design within its repairs.
    director_model: str = "gemini-3.6-flash"
    director_fallback_model: str = "gemini-3.1-flash-lite"
    # tried after those two when both are unavailable (availability first; Groq can't take ~10K-token calls)
    director_extra_models: list[str] = ["gemini-3.5-flash-lite", "gemini-3.7-flash", "gemini-3.8-flash", "gemini-3.5-flash"]
    matcher_model: str = "openai/gpt-oss-120b"     # one call per scene, ~2K tokens in: fits Groq's free limits; 20b was too inconsistent
    texts_checker_model: str = "openai/gpt-oss-120b"   # reviews the letter: faithful, safe, nothing left out (~3K tokens)
    # The Author (M3b) writes new components; the judge looks at their renders. Tried in order, the next one when a
    # model is unavailable: ordered by AVAILABILITY on the free tiers (probed 2026-12-02: Groq and the flash-lite
    # models answered, the bigger Gemini models were overloaded). The judge needs vision: Gemini only here.
    author_models: list[str] = ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    judge_models: list[str] = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.7-flash"]
    concept_strategy: str = "plan"                 # plan (locked 2026-11-23) | parallel | sequential; see concepts/generator.py
    llm_rpm: int = 15                              # requests/minute for models not listed below
    llm_rpm_by_model: dict[str, int] = {           # free-tier limits we know or have observed
        "gemini-3.1-flash-lite": 15,
        "gemini-3.6-flash": 10,                    # 429s seen at 15; real limit unknown, so stay below
        "openai/gpt-oss-120b": 30,
        "openai/gpt-oss-20b": 30,
        "qwen/qwen3.8-27b": 30,
    }
    llm_tpm_by_model: dict[str, int] = {           # tokens/minute (input + output), where the provider limits it
        "openai/gpt-oss-120b": 8000,
        "openai/gpt-oss-20b": 8000,
        "qwen/qwen3.8-27b": 8000,
    }
    llm_max_wait: float = 20.0                     # give up (LLMBusy) if no slot frees within this many seconds
    storage_dir: Path = ROOT / "var" / "storage"   # local dev storage
    cookie_secure: bool = False                    # True behind HTTPS
    gift_secret: str = ""                          # signs recipients' tokens and media URLs; "" = dev key in var/
    public_base_url: str = "http://127.0.0.1:8000"   # where gift and edit links point (and the publish smoke test)
    publish_smoke_test: bool = True                # the publish job opens the live link before telling the sender
    trust_proxy: bool = False                      # True behind our proxy: the client address is X-Forwarded-For


@lru_cache
def settings() -> Settings:
    return Settings()
