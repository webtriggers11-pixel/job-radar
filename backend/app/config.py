"""Settings loaded from environment variables and the repo-root .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    database_url: str
    # Only for local demos (scripts/demo_db.py): read and write this schema instead.
    database_schema: str | None = None

    alerts_gmail_address: str | None = None
    alerts_gmail_app_password: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: int | None = None
    groq_api_key: SecretStr | None = None
    groq_model: str | None = None
    gemini_api_key: SecretStr | None = None
    gemini_model: str | None = None
    adzuna_app_id: str | None = None
    adzuna_app_key: SecretStr | None = None
    tz: str = "Asia/Kolkata"

    # Dashboard (Phase 2). Make the hash with: python -m scripts.hash_password
    dashboard_password_hash: SecretStr | None = None
    session_secret: SecretStr | None = None
    cookie_secure: bool = True  # set false only for local http development


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
