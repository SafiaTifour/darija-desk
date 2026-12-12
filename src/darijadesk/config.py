"""Application settings loaded from the environment."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration; every value comes from the environment or .env."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_model: str = "openai/gpt-oss-120b"
    llm_fallback_model: str | None = None
    llm_api_key: SecretStr = SecretStr("")
    llm_cache_mode: Literal["live", "record", "replay"] = "live"
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 3

    telegram_bot_token: SecretStr = SecretStr("")
    http_api_key: SecretStr = SecretStr("")
    admin_api_key: SecretStr = SecretStr("")
    http_host: str = "127.0.0.1"
    http_port: int = Field(default=8000, ge=1, le=65535)

    session_hash_secret: SecretStr = SecretStr("dev-only-change-me")
    session_ttl_minutes: int = Field(default=30, ge=1)
    verification_max_failures: int = Field(default=3, ge=1)
    verification_lock_minutes: int = Field(default=15, ge=1)

    daily_budget_usd: float = Field(default=1.0, ge=0.0)
    conversation_token_budget: int = Field(default=20_000, ge=1)
    retention_days: int = Field(default=30, ge=1)

    database_path: Path = Path("data/darijadesk.db")
    shop_pack_dir: Path = Path("shops/sample-electronics")
    cache_dir: Path = Path("evals/cache/llm")
    results_dir: Path = Path("evals/results")
    pricing_path: Path = Path("config/pricing.yaml")

    @property
    def is_dev_secret(self) -> bool:
        """Whether the session hash secret is still the development default."""
        return self.session_hash_secret.get_secret_value() == "dev-only-change-me"
