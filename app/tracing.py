"""Структурированная трассировка работы агента (JSONL) с маскированием PII и секретов."""

from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
_SK_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b")
_CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")


def mask_email(email: str) -> str:
    """Маскирует email, сохраняя только первую букву и домен."""
    cleaned = email.strip()
    if "@" not in cleaned:
        return "***"
    local, domain = cleaned.split("@", 1)
    prefix = local[0] if local else "*"
    return f"{prefix}***@{domain}"


def sanitize_text(text: str | None) -> str | None:
    """Удаляет возможные токены/секреты и маскирует email в текстовых полях."""
    if text is None:
        return None
    result = _BEARER_RE.sub(r"\1***", text)
    result = _SK_KEY_RE.sub("***", result)
    result = _CARD_RE.sub("***", result)
    api_key = os.getenv("LLM_API_KEY", "").strip()
    if api_key:
        result = result.replace(api_key, "***")
    result = _EMAIL_RE.sub(lambda m: mask_email(m.group(0)), result)
    return result


def sanitize_arguments(arguments: Any) -> dict[str, Any]:
    """Keep only bounded, relevant fields; recursively redact unexpected values."""
    if not isinstance(arguments, dict):
        return {"raw_type": type(arguments).__name__}
    def redact(value: Any) -> Any:
        if isinstance(value, dict):
            return {str(key)[:40]: "***" if any(word in str(key).lower() for word in ("key", "token", "secret", "password", "authorization")) else redact(item)
                    for key, item in list(value.items())[:10]}
        if isinstance(value, list):
            return [redact(item) for item in value[:10]]
        if isinstance(value, str):
            return "[redacted]"
        return value if isinstance(value, (int, float, bool)) or value is None else type(value).__name__
    cleaned: dict[str, Any] = {}
    for key, value in arguments.items():
        if key == "email" and isinstance(value, str):
            cleaned[key] = mask_email(value)
        elif key == "order_id" and isinstance(value, str):
            cleaned[key] = value[:24] if re.fullmatch(r"A-\d{1,8}", value[:24], re.IGNORECASE) else "[invalid]"
        elif key in ("query", "reason"):
            cleaned[f"{key}_length"] = len(value) if isinstance(value, str) else None
        else:
            cleaned[key[:40]] = redact(value) if isinstance(value, (dict, list)) else "[excluded]"
    return cleaned


@dataclass
class TraceBuilder:
    """Накапливает события одного запроса агента и формирует итоговый словарь trace."""

    session_id: str
    agent_version: str
    prompt_version: str
    model: str
    llm_mode: str
    trace_id: str = field(default_factory=lambda: f"req_{uuid.uuid4().hex[:12]}")
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    llm_calls_count: int = 0
    llm_errors_count: int = 0
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    retrieval_results: list[dict[str, Any]] = field(default_factory=list)
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    token_usage_complete: bool = True
    confirmation_status: str = "none"

    def record_llm_attempt(self) -> None:
        self.llm_calls_count += 1

    def record_llm_error(self) -> None:
        self.llm_errors_count += 1
        self.token_usage_complete = False

    def record_llm_call(
        self,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        total_tokens: int | None = None,
    ) -> None:
        if prompt_tokens is None or completion_tokens is None or total_tokens is None:
            self.token_usage_complete = False
        if prompt_tokens is not None:
            self.prompt_tokens = (self.prompt_tokens or 0) + prompt_tokens
        if completion_tokens is not None:
            self.completion_tokens = (self.completion_tokens or 0) + completion_tokens
        if total_tokens is not None:
            self.total_tokens = (self.total_tokens or 0) + total_tokens

    def record_tool_call(
        self,
        step: int,
        tool_name: str,
        arguments: Any,
        ok: bool,
        duration_ms: float,
        error: str | None = None,
        retrieval_hits: list[dict[str, Any]] | None = None,
    ) -> None:
        self.tool_calls.append(
            {
                "step": step,
                "tool_name": tool_name,
                "arguments": sanitize_arguments(arguments),
                "ok": ok,
                "duration_ms": round(duration_ms, 2),
                "error": "tool_error" if error else None,
            }
        )
        if retrieval_hits is not None:
            query_val = arguments.get("query", "") if isinstance(arguments, dict) else ""
            self.retrieval_results.append(
                {
                    "query": sanitize_text(str(query_val)),
                    "hits": [
                        {
                            "chunk_id": hit.get("chunk_id"),
                            "source": hit.get("source"),
                            "section": hit.get("section"),
                            "score": hit.get("score"),
                        }
                        for hit in retrieval_hits
                    ],
                }
            )

    def build(
        self,
        status: str,
        latency_ms: float,
        error: str | None = None,
        confirmation_status: str | None = None,
    ) -> dict[str, Any]:
        final_conf = confirmation_status if confirmation_status is not None else self.confirmation_status
        return {
            "trace_id": self.trace_id,
            "request_id": self.trace_id,
            "session_id": self.session_id,
            "timestamp": self.timestamp,
            "agent_version": self.agent_version,
            "prompt_version": self.prompt_version,
            "model": self.model,
            "llm_mode": self.llm_mode,
            "latency_ms": round(latency_ms, 2),
            "llm_calls_count": self.llm_calls_count,
            "llm_errors_count": self.llm_errors_count,
            "tool_calls_count": len(self.tool_calls),
            "tool_calls": self.tool_calls,
            "retrieval_results": self.retrieval_results,
            "tokens": {
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.total_tokens,
                "complete": self.token_usage_complete and self.llm_calls_count > 0,
            },
            "status": status,
            "confirmation_status": final_conf,
            "error": sanitize_text(error),
        }


class TraceLogger:
    """Записывает структурированные трассы в JSONL-файл."""

    def __init__(self, log_path: Path | str) -> None:
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, trace: dict[str, Any]) -> None:
        line = json.dumps(trace, ensure_ascii=False)
        # Дополнительная страховка от случайного попадания API-ключа в JSONL.
        safe_line = sanitize_text(line) or line
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(safe_line + "\n")
