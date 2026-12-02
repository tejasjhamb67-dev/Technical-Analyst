"""Runtime settings read from environment variables / .env. Keys are never logged."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    upstox_api_key: SecretStr | None = None
    upstox_api_secret: SecretStr | None = None
    upstox_redirect_uri: str = "http://127.0.0.1:8000/auth/upstox/callback"
    kite_api_key: SecretStr | None = None
    kite_api_secret: SecretStr | None = None
    alphavantage_api_key: SecretStr | None = None
    twelvedata_api_key: SecretStr | None = None

    default_capital_inr: float = 1_000_000
    default_risk_pct: float = 1.0
    cache_dir: Path = Field(default=ROOT / "data" / "cache")
    reports_dir: Path = Field(default=ROOT / "reports")
    ui_base_url: str = "http://localhost:5173"


@lru_cache
def get_settings() -> Settings:
    return Settings()
