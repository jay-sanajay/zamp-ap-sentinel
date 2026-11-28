"""Runtime configuration, loaded from environment / .env."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Zamp AP Sentinel"
    environment: str = "development"

    database_url: str = f"sqlite+aiosqlite:///{BACKEND_DIR / 'ap_sentinel.db'}"

    # Google Gemini via the official google-genai SDK (free tier). Key is read from env only.
    gemini_api_key: str = ""
    gemini_extraction_model: str = "gemini-3.5-flash-lite"  # extraction + implicit PO match (or gemini-3.8-flash)
    gemini_triage_model: str = "gemini-3.5-flash-lite"  # summaries, vendor emails, policy parsing
    billing_tier: str = "Free Tier"

    # "auto" -> live Gemini calls when GEMINI_API_KEY is set, otherwise the offline
    # deterministic stand-in (regex extraction + templated text) so the demo still runs.
    llm_mode: str = "auto"  # auto | live | offline
    llm_max_attempts: int = 5  # exponential backoff attempts per Gemini call (free tier 429s are common)
    llm_timeout_s: float = 60.0

    max_upload_mb: int = 10
    storage_dir: Path = BACKEND_DIR / "storage" / "uploads"
    samples_dir: Path = BACKEND_DIR.parent / "test_invoices"
    manual_minutes_per_invoice: int = 12  # baseline for "hours saved"
    review_minutes_per_invoice: int = 3  # human time still spent on a NEEDS_REVIEW item

    # Comma-separated exact origins, e.g. "http://localhost:3000,https://ap-sentinel.vercel.app".
    # "*" allows any origin (no credentials are used, so this is safe for a public demo).
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    # Optional regex for preview deploys, e.g. r"https://ap-sentinel(-[a-z0-9-]+)?\.vercel\.app"
    cors_origin_regex: str = ""
    seed_on_startup: bool = True

    @property
    def use_live_llm(self) -> bool:
        if self.llm_mode == "live":
            return True
        if self.llm_mode == "offline":
            return False
        return bool(self.gemini_api_key)

    @property
    def extraction_model(self) -> str:
        return self.gemini_extraction_model

    @property
    def triage_model(self) -> str:
        return self.gemini_triage_model

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    @property
    def cors_regex(self) -> str:
        local = r"https?://(localhost|127\.0\.0\.1)(:\d+)?"
        return f"(?:{local})|(?:{self.cors_origin_regex})" if self.cors_origin_regex else local


@lru_cache
def get_settings() -> Settings:
    return Settings()
