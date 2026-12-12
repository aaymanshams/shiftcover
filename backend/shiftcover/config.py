"""All runtime settings come from environment variables (see .env.example)."""

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    database_url: str = "postgresql+psycopg://shiftcover:shiftcover@localhost:5433/shiftcover"

    @field_validator("database_url")
    @classmethod
    def _use_psycopg(cls, v: str) -> str:
        # Hosted Postgres (Neon, Render) hands out postgres:// URLs; SQLAlchemy needs the driver.
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix) :]
        return v

    # LLM
    llm_provider: str = "mock"  # "mock" or "anthropic"
    llm_model: str = "claude-opus-5-5"
    llm_effort: str = "low"
    anthropic_api_key: str | None = None
    llm_daily_budget_usd: float = 2.0  # past this, the app falls back to the mock provider

    # Worker
    run_worker_in_process: bool = True  # a thread inside the API process (used on free hosting)
    worker_poll_seconds: float = 0.5

    # Public demo protections
    admin_token: str = "dev-admin-token"
    rate_limit_per_minute: int = 30
    cors_origins: str = "http://localhost:5173"

    # Optional Twilio WhatsApp sandbox
    twilio_enabled: bool = False
    twilio_account_sid: str | None = None
    twilio_auth_token: str | None = None
    twilio_whatsapp_from: str = "whatsapp:+14155238886"
    # Your own number, kept only in the environment and never written to the database.
    demo_whatsapp_to: str | None = None
    demo_whatsapp_caregiver_id: int = 1
    public_base_url: str | None = None  # used to validate Twilio webhook signatures

    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
