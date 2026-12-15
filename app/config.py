"""Конфигурация проекта и бизнес-константы магазина курсов."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DOCS_DIR = PROJECT_ROOT / "docs"

# Загружаем переменные окружения из .env, если файл существует.
load_dotenv(PROJECT_ROOT / ".env")

DEFAULT_SQL_PATH = DATA_DIR / "shop.sql"
DEFAULT_DB_PATH = DATA_DIR / "shop.db"
DEFAULT_APP_STATE_DB_PATH = DATA_DIR / "runtime" / "app_state.db"
DEFAULT_TRACE_LOG_PATH = DATA_DIR / "runtime" / "traces.jsonl"
RULES_DOC_PATH = DOCS_DIR / "rules.md"
COURSES_DOC_PATH = DOCS_DIR / "courses.md"
BASELINE_PROMPT_PATH = PROJECT_ROOT / "prompts" / "baseline.md"
IMPROVED_PROMPT_PATH = PROJECT_ROOT / "prompts" / "improved.md"

# Фиксированная дата магазина (не используем текущую системную дату).
DEFAULT_BUSINESS_DATE_STR = "2026-12-15"


def get_business_date(override: date | None = None) -> date:
    """Возвращает рабочую дату магазина (или переданную дату для тестов)."""
    if override is not None:
        return override
    raw_value = os.getenv("BUSINESS_DATE", DEFAULT_BUSINESS_DATE_STR).strip()
    return date.fromisoformat(raw_value)


BUSINESS_DATE: date = get_business_date()

# Граничные значения бизнес-правил из docs/rules.md.
REFUND_MIN_PAID_DATE = date(2026, 12, 1)
REFUND_MAX_PROGRESS_EXCLUSIVE = 30
CERT_MIN_PROGRESS_INCLUSIVE = 80
REFUND_TRANSFER_DAYS = "5–10 рабочих дней"

# Ожидаемые размеры исходных таблиц из shop.sql.
EXPECTED_TABLE_COUNTS: dict[str, int] = {
    "customers": 50,
    "courses": 10,
    "orders": 120,
    "refunds": 17,
    "certificates": 5,
}

# Настройки подключения SQLite.
SQLITE_BUSY_TIMEOUT_MS = 5000

# Настройки сессий и агента.
ACTION_TTL_MINUTES = 10
MAX_SESSION_HISTORY_MESSAGES = 20
MAX_AGENT_STEPS = 6
MAX_USER_MESSAGE_LENGTH = 2000
MAX_TOOL_RESULT_CHARS = 8000
MAX_REQUEST_TIME_SEC = 120.0
MAX_TOOL_TIME_SEC = 10.0

# Параметры внешнего LLM API (ключ берётся только из окружения, без вывода и хранения в коде).
DEFAULT_LLM_MODE = "mock"
DEFAULT_LLM_PROVIDER = "teacher_api"
DEFAULT_LLM_BASE_URL = "http://77.50.203.6/v1"
DEFAULT_LLM_MODEL = "qwen3.6-27b"
DEFAULT_LLM_TIMEOUT_SEC = 30.0
DEFAULT_LLM_TEMPERATURE = 0.0
DEFAULT_LLM_MAX_TOKENS = 1024
