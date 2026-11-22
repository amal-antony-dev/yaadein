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
    gemini_model: str = "gemini-3.1-flash-lite"   # interviewer (locked 2026-11-22)
    concept_model: str = "gemini-3.6-flash"        # concept stage (stronger, latency matters less)
    llm_rpm: int = 15                              # requests/minute per model (Gemini free tier: 15)
    llm_max_wait: float = 20.0                     # give up (LLMBusy) if no slot frees within this many seconds
    storage_dir: Path = ROOT / "var" / "storage"   # local dev storage
    cookie_secure: bool = False                    # True behind HTTPS


@lru_cache
def settings() -> Settings:
    return Settings()
