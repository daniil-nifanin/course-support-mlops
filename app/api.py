"""Small FastAPI surface over the existing agent and session store."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.agent import AgentResponse, create_agent
from app.config import DATA_DIR, DEFAULT_APP_STATE_DB_PATH, DEFAULT_TRACE_LOG_PATH, MAX_USER_MESSAGE_LENGTH
from app.feedback import FeedbackStore, matching_trace
from app.llm.base import BaseLLMAdapter, LLMResponse
from app.llm.mock_adapter import MockLLMAdapter
from app.llm.provider_adapter import ProviderConfig, ProviderLLMAdapter
from app.rag import DocumentRAG
from app.session_store import SessionStore
from app.tracing import TraceBuilder, TraceLogger


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=MAX_USER_MESSAGE_LENGTH)
    session_id: str | None = Field(default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")

    @field_validator("message")
    @classmethod
    def strip_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("message must not be blank")
        return value


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(pattern=r"^req_[0-9a-f]{12}$")
    session_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    rating: int = Field(strict=True, ge=0, le=2)
    category: Literal["correctness", "clarity", "safety", "other"] = "other"


def _default_mock() -> MockLLMAdapter:
    return MockLLMAdapter(handler=lambda _messages, _tools: LLMResponse(
        content="Тестовый ответ (mock-режим).", finish_reason="stop"
    ))


def _database_healthy(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as conn:
            return conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    except (OSError, sqlite3.Error):
        return False


def create_app(
    *,
    version: str | None = None,
    mode: str | None = None,
    db_path: Path | None = None,
    state_db_path: Path | None = None,
    trace_path: Path | None = None,
    feedback_db_path: Path | None = None,
    llm_adapter: BaseLLMAdapter | None = None,
    active_version_path: Path | None = None,
) -> FastAPI:
    """Build an API with injectable mock adapter and disposable databases."""
    pointer_path = Path(active_version_path or os.getenv("ACTIVE_VERSION_PATH", DATA_DIR / "runtime" / "active_version.json"))
    active_release = json.loads(pointer_path.read_text(encoding="utf-8")) if pointer_path.is_file() else None
    selected_version = version or os.getenv("AGENT_VERSION") or (active_release["agent_version"] if active_release else "improved")
    selected_mode = mode or os.getenv("LLM_MODE", "mock")
    if selected_mode not in ("mock", "real"):
        raise ValueError("LLM_MODE must be 'mock' or 'real'")
    shop_path = Path(db_path or os.getenv("SHOP_DB_PATH", DATA_DIR / "runtime" / "shop.db"))
    state_path = Path(state_db_path or os.getenv("APP_STATE_DB_PATH", DEFAULT_APP_STATE_DB_PATH))
    log_path = Path(trace_path or os.getenv("TRACE_LOG_PATH", DEFAULT_TRACE_LOG_PATH))
    feedback_path = Path(feedback_db_path or os.getenv("FEEDBACK_DB_PATH", state_path.with_name("feedback.db")))
    store = SessionStore(state_path)
    logger = TraceLogger(log_path)
    if llm_adapter is not None:
        llm = llm_adapter
    elif selected_mode == "real":
        provider = ProviderConfig.from_env()
        if not provider.api_key:
            raise ValueError("LLM_API_KEY is required when LLM_MODE=real")
        llm = ProviderLLMAdapter(config=provider)
    else:
        llm = _default_mock()
    rag = DocumentRAG() if selected_version.lower() == "improved" else None
    agent = create_agent(selected_version, llm, store, db_path=shop_path, rag=rag, trace_logger=logger)
    app = FastAPI(title="Course Support Agent", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.agent = agent

    def local_trace(status: str, started: float, error: str | None = None) -> str:
        prompt_version = agent._load_system_prompt()[1]
        builder = TraceBuilder(session_id="", agent_version=agent.agent_version,
                               prompt_version=prompt_version, model=llm.model_name,
                               llm_mode=llm.mode)
        trace = builder.build(status=status, latency_ms=(time.perf_counter() - started) * 1000,
                              error=error)
        try:
            logger.write(trace)
        except OSError:
            pass
        return trace["request_id"]

    @app.exception_handler(RequestValidationError)
    def validation_error(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        request_id = local_trace("validation_error", time.perf_counter(), "invalid_request")
        return JSONResponse(status_code=422, content={
            "request_id": request_id, "detail": "Некорректный запрос: проверьте message и session_id."
        })

    @app.get("/health")
    def health() -> JSONResponse:
        started = time.perf_counter()
        healthy = _database_healthy(shop_path) and _database_healthy(state_path)
        request_id = local_trace("success" if healthy else "unhealthy", started,
                                 None if healthy else "local_database_unavailable")
        return JSONResponse(status_code=200 if healthy else 503, content={
            "request_id": request_id, "status": "ok" if healthy else "unavailable"
        })

    @app.get("/version")
    def version_info() -> dict[str, Any]:
        started = time.perf_counter()
        prompt = agent.prompt_path.read_bytes()
        result = {
            "agent_version": agent.agent_version,
            "llm_mode": llm.mode,
            "model": llm.model_name,
            "prompt_version": agent._load_system_prompt()[1],
            "prompt_sha256": hashlib.sha256(prompt).hexdigest(),
            "rag": rag.manifest_info() if rag else None,
            "git_commit": os.getenv("APP_GIT_COMMIT") or None,
            "active_release": ({
                "release_id": active_release["release_id"],
                "registry_model": active_release["registry_model"],
                "registry_version": active_release["registry_version"],
                "registry_role": active_release.get("registry_role", "active_candidate"),
                "measured_git_commit": active_release["measured_git_commit"],
            } if active_release and selected_version == active_release["agent_version"] else None),
        }
        result["request_id"] = local_trace("success", started)
        return result

    @app.post("/ask")
    def ask(payload: AskRequest) -> JSONResponse:
        started = time.perf_counter()
        if payload.session_id and not store.session_exists(payload.session_id):
            request_id = local_trace("unknown_session", started, "unknown_session")
            return JSONResponse(status_code=404, content={
                "request_id": request_id, "detail": "Сессия не найдена. Начните новый диалог без session_id."
            })
        try:
            response: AgentResponse = agent.handle_message(payload.message, payload.session_id)
        except Exception:
            request_id = local_trace("internal_error", started, "internal_error")
            return JSONResponse(status_code=500, content={
                "request_id": request_id, "detail": "Не удалось обработать запрос. Повторите позже."
            })
        pending = response.pending_action
        body: dict[str, Any] = {
            "request_id": response.trace["request_id"],
            "session_id": response.session_id,
            "reply": response.reply,
            "agent_version": response.agent_version,
            "status": response.status,
            "pending_action": ({
                "action_id": pending.action_id,
                "action_type": pending.action_type,
                "order_id": pending.order_id,
                "expires_at": pending.expires_at,
            } if pending else None),
        }
        status_code = {
            "llm_error": 503, "tool_timeout": 504, "token_limit": 502,
            "limit_reached": 504, "confirmation_failed": 409,
            "validation_error": 400,
        }.get(response.status, 200)
        if status_code >= 500 or response.status == "confirmation_failed":
            body["reply"] = "Не удалось завершить запрос. Проверьте состояние перед повтором."
        return JSONResponse(status_code=status_code, content=body)

    @app.post("/feedback")
    def feedback(payload: FeedbackRequest) -> JSONResponse:
        started = time.perf_counter()
        trace = (matching_trace(log_path, payload.request_id, payload.session_id)
                 if store.session_exists(payload.session_id) else None)
        if trace is None or not trace.get("session_id"):
            local_trace("feedback_not_found", started, "unknown_request")
            return JSONResponse(status_code=404, content={"detail": "Запрос для оценки не найден в этой сессии."})
        try:
            FeedbackStore(feedback_path).submit(payload.request_id, payload.rating, payload.category, trace)
        except sqlite3.IntegrityError:
            local_trace("feedback_duplicate", started, "duplicate_feedback")
            return JSONResponse(status_code=409, content={"detail": "Оценка этого ответа уже сохранена."})
        except (OSError, sqlite3.Error, ValueError, KeyError):
            local_trace("internal_error", started, "feedback_unavailable")
            return JSONResponse(status_code=503, content={"detail": "Не удалось сохранить оценку. Повторите позже."})
        feedback_request_id = local_trace("feedback_received", started)
        return JSONResponse(status_code=200, content={
            "request_id": payload.request_id, "feedback_request_id": feedback_request_id,
            "status": "recorded",
        })

    return app


app = create_app()
