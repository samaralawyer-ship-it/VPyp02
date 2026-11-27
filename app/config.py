"""Настройки сервиса."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent.parent
load_dotenv(BASE / ".env")


def _get_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _get_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str
    chat_model: str
    db_path: Path
    rate_limit_per_minute: int
    llm_timeout: float
    log_level: str

    @property
    def llm_configured(self) -> bool:
        return bool(self.api_key)


settings = Settings(
    api_key=os.getenv("PROXYAPI_KEY", "").strip(),
    base_url=os.getenv("LLM_BASE_URL", "https://api.proxyapi.ru/openai/v1").rstrip("/"),
    chat_model=os.getenv("CHAT_MODEL", "gpt-4o-mini").strip(),
    db_path=BASE / os.getenv("DB_PATH", "./data/triage.db"),
    rate_limit_per_minute=_get_int("RATE_LIMIT_PER_MINUTE", 20),
    llm_timeout=_get_float("LLM_TIMEOUT", 30.0),
    log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
)