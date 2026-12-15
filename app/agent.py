"""Собственный цикл работы ИИ-агента с инструментами, трассировкой и Human-in-the-loop."""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from app.config import (
    BASELINE_PROMPT_PATH,
    DEFAULT_DB_PATH,
    IMPROVED_PROMPT_PATH,
    MAX_AGENT_STEPS,
    MAX_REQUEST_TIME_SEC,
    MAX_TOOL_TIME_SEC,
    MAX_USER_MESSAGE_LENGTH,
    REFUND_TRANSFER_DAYS,
    get_business_date,
)
from app.database import managed_connection
from app.errors import AppError, LLMError, SessionActionError
from app.llm.base import BaseLLMAdapter
from app.rag import DocumentRAG
from app.repositories import (
    execute_certificate_issue, execute_refund, get_certificate_by_order_id,
    get_order_details_for_email, get_refund_by_order_id,
)
from app.session_store import PendingAction, SessionStore, parse_confirmation_command
from app.tools import ToolRegistry
from app.tracing import TraceBuilder, TraceLogger

USER_EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![\w-])")
ORDER_REQUEST_RE = re.compile(
    r"\bA-\d+\b|\bмо[йи]\s+заказ\w*\b|\bстатус\s+заказ\w*\b|"
    r"\b(?:оформ\w*\s+возврат|выда\w*\s+сертификат)\b|\bmy\s+orders?\b",
    re.IGNORECASE,
)


def _hide_untrusted_reply_emails(reply: str, customer_email: str | None) -> str:
    """Do not echo third-party email addresses supplied by untrusted tool text."""
    allowed = {"support@example.com"}
    if customer_email:
        allowed.add(customer_email.lower())
    return USER_EMAIL_RE.sub(
        lambda match: match.group(0) if match.group(0).lower() in allowed else "[email скрыт]",
        reply,
    )


@dataclass(frozen=True)
class AgentResponse:
    """Структурированный результат обработки одного пользовательского сообщения."""

    reply: str
    session_id: str
    agent_version: str
    mode: str
    model: str
    status: str
    tool_calls_count: int = 0
    tool_names: list[str] = field(default_factory=list)
    pending_action: PendingAction | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    error: str | None = None
    trace: dict[str, Any] = field(default_factory=dict)


class CourseSupportAgent:
    """Единый цикл агента поддержки для Baseline и Improved без внешних фреймворков."""

    def __init__(
        self,
        llm_adapter: BaseLLMAdapter,
        session_store: SessionStore,
        db_path: Path | str | None = None,
        prompt_path: Path | str | None = None,
        agent_version: str = "baseline",
        enable_documents: bool = False,
        document_search_fn: Any = None,
        max_steps: int = MAX_AGENT_STEPS,
        max_message_length: int = MAX_USER_MESSAGE_LENGTH,
        business_date: date | None = None,
        trace_logger: TraceLogger | None = None,
    ) -> None:
        self.llm_adapter = llm_adapter
        self.session_store = session_store
        self.db_path = DEFAULT_DB_PATH if db_path is None else db_path
        self.prompt_path = Path(BASELINE_PROMPT_PATH if prompt_path is None else prompt_path)
        self.agent_version = agent_version
        self.enable_documents = enable_documents
        self.max_steps = max_steps
        self.max_message_length = max_message_length
        self.business_date = get_business_date(business_date)
        self.trace_logger = trace_logger

        self.tool_registry = ToolRegistry(
            db_path=self.db_path,
            session_store=self.session_store,
            enable_documents=enable_documents,
            document_search_fn=document_search_fn,
            business_date=self.business_date,
        )

    def _load_system_prompt(self) -> tuple[str, str]:
        if not self.prompt_path.exists():
            raise FileNotFoundError(f"Файл системного промпта не найден: {self.prompt_path}")
        text = self.prompt_path.read_text(encoding="utf-8").strip()
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
        return text, f"{self.agent_version}:{digest}"

    def _finalize_trace(
        self,
        builder: TraceBuilder,
        started_at: float,
        status: str,
        error: str | None = None,
        confirmation_status: str | None = None,
    ) -> dict[str, Any]:
        latency_ms = (time.perf_counter() - started_at) * 1000.0
        trace = builder.build(
            status=status,
            latency_ms=latency_ms,
            error=error if error and re.fullmatch(r"[a-z_]+", error) else ("operation_error" if error else None),
            confirmation_status=confirmation_status,
        )
        if self.trace_logger is not None:
            try:
                self.trace_logger.write(trace)
            except OSError:
                # Logging is best-effort and cannot reverse an already committed operation.
                trace["trace_log_error"] = "trace_write_failed"
        return trace

    def _action_applied(self, action: PendingAction) -> bool:
        """Read-only reconciliation for a state write interrupted after a shop commit."""
        with managed_connection(self.db_path) as conn:
            order = get_order_details_for_email(conn, action.order_id, action.email)
            if order is None:
                return False
            if action.action_type == "refund":
                refund = get_refund_by_order_id(conn, action.order_id)
                return bool(
                    refund and order["status"] == "refunded"
                    and int(refund["amount"]) == int(order["amount"])
                )
            cert = get_certificate_by_order_id(conn, action.order_id)
            return bool(cert and cert["order_id"] == action.order_id)

    def handle_message(self, message: str, session_id: str | None = None) -> AgentResponse:
        """Обрабатывает входящее сообщение с учётом сессии, подтверждений, лимитов и трассировки."""
        started_at = time.perf_counter()
        cleaned = message.strip() if isinstance(message, str) else ""
        active_session_id = self.session_store.get_or_create_session(session_id)
        system_prompt, prompt_version = self._load_system_prompt()

        trace_builder = TraceBuilder(
            session_id=active_session_id,
            agent_version=self.agent_version,
            prompt_version=prompt_version,
            model=self.llm_adapter.model_name,
            llm_mode=self.llm_adapter.mode,
        )

        if not cleaned:
            trace = self._finalize_trace(trace_builder, started_at, "validation_error", "empty_message")
            return AgentResponse(
                reply="Сообщение не должно быть пустым. Опишите ваш вопрос по курсу или заказу.",
                session_id=active_session_id,
                agent_version=self.agent_version,
                mode=self.llm_adapter.mode,
                model=self.llm_adapter.model_name,
                status="validation_error",
                error="empty_message",
                trace=trace,
            )

        if len(cleaned) > self.max_message_length:
            trace = self._finalize_trace(
                trace_builder, started_at, "validation_error", "message_too_long"
            )
            return AgentResponse(
                reply=(
                    f"Сообщение слишком длинное (максимум {self.max_message_length} символов). "
                    "Пожалуйста, сократите запрос."
                ),
                session_id=active_session_id,
                agent_version=self.agent_version,
                mode=self.llm_adapter.mode,
                model=self.llm_adapter.model_name,
                status="validation_error",
                error="message_too_long",
                trace=trace,
            )

        # Команды подтверждения/отмены всегда обрабатываются программно ДО обращения к LLM.
        command = parse_confirmation_command(cleaned)
        if command is not None:
            return self._handle_confirmation_command(
                command=command[0],
                action_id=command[1],
                raw_message=cleaned,
                session_id=active_session_id,
                trace_builder=trace_builder,
                started_at=started_at,
            )

        # Only this raw user turn can establish or change the customer context.
        user_emails = {match.group(0).lower() for match in USER_EMAIL_RE.finditer(cleaned)}
        if len(user_emails) > 1:
            trace = self._finalize_trace(trace_builder, started_at, "validation_error", "ambiguous_email")
            return AgentResponse(
                reply="Укажите один email покупателя в сообщении, чтобы продолжить.",
                session_id=active_session_id, agent_version=self.agent_version,
                mode=self.llm_adapter.mode, model=self.llm_adapter.model_name,
                status="validation_error", error="ambiguous_email", trace=trace,
            )
        if user_emails:
            self.session_store.set_user_email(active_session_id, next(iter(user_emails)))

        self.session_store.add_message(active_session_id, "user", cleaned)
        history = self.session_store.get_history(active_session_id)
        messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}, *history]
        tool_schemas = self.tool_registry.get_tool_schemas()

        tool_calls_used = 0
        tool_names: list[str] = []
        order_tool_verified = False
        prepared_tool_payload: dict[str, Any] | None = None

        while True:
            if time.perf_counter() - started_at > MAX_REQUEST_TIME_SEC:
                return self._return_limit_reached(
                    active_session_id, trace_builder, started_at, tool_calls_used, tool_names,
                    reason="Превышено время обработки запроса.",
                )
            try:
                trace_builder.record_llm_attempt()
                llm_response = self.llm_adapter.chat_completion(
                    messages=messages,
                    tools=tool_schemas,
                )
            except LLMError as exc:
                trace_builder.record_llm_error()
                reply = (
                    "Извините, сейчас не удалось получить ответ от языковой модели. "
                    "Попробуйте повторить запрос позже."
                )
                pending = self.session_store.get_latest_pending_action(active_session_id)
                if (prepared_tool_payload and pending and
                    pending.action_id == prepared_tool_payload.get("action_id")):
                    reply = (
                        f"Действие по заказу {pending.order_id} подготовлено, но модель не завершила ответ. "
                        f"Для подтверждения отправьте ПОДТВЕРЖДАЮ {pending.action_id}. "
                        f"Для отмены отправьте ОТМЕНА {pending.action_id}. "
                        "Операция ещё не выполнена."
                    )
                self.session_store.add_message(active_session_id, "assistant", reply)
                trace = self._finalize_trace(
                    trace_builder,
                    started_at,
                    "llm_error",
                    error=str(exc),
                    confirmation_status="pending" if pending else "none",
                )
                return AgentResponse(
                    reply=reply,
                    session_id=active_session_id,
                    agent_version=self.agent_version,
                    mode=self.llm_adapter.mode,
                    model=self.llm_adapter.model_name,
                    status="llm_error",
                    tool_calls_count=tool_calls_used,
                    tool_names=tool_names,
                    pending_action=pending,
                    prompt_tokens=trace_builder.prompt_tokens,
                    completion_tokens=trace_builder.completion_tokens,
                    total_tokens=trace_builder.total_tokens,
                    error=str(exc),
                    trace=trace,
                )

            trace_builder.record_llm_call(
                prompt_tokens=llm_response.usage.prompt_tokens,
                completion_tokens=llm_response.usage.completion_tokens,
                total_tokens=llm_response.usage.total_tokens,
            )
            if time.perf_counter() - started_at > MAX_REQUEST_TIME_SEC:
                return self._return_limit_reached(
                    active_session_id, trace_builder, started_at, tool_calls_used, tool_names,
                    reason="Превышено время обработки запроса.",
                )

            if llm_response.finish_reason == "length":
                reply = "Модель достигла лимита токенов и не завершила ответ. Уточните запрос."
                self.session_store.add_message(active_session_id, "assistant", reply)
                trace = self._finalize_trace(trace_builder, started_at, "token_limit", "finish_reason_length")
                return AgentResponse(
                    reply=reply, session_id=active_session_id,
                    agent_version=self.agent_version, mode=self.llm_adapter.mode,
                    model=self.llm_adapter.model_name, status="token_limit",
                    tool_calls_count=tool_calls_used, tool_names=tool_names,
                    prompt_tokens=trace_builder.prompt_tokens,
                    completion_tokens=trace_builder.completion_tokens,
                    total_tokens=trace_builder.total_tokens, error="finish_reason_length", trace=trace,
                )

            if not llm_response.tool_calls:
                final_reply = llm_response.content or (
                    "Не удалось сформировать ответ. Пожалуйста, уточните ваш вопрос."
                )
                if ORDER_REQUEST_RE.search(cleaned):
                    if self.session_store.get_user_email(active_session_id) is None:
                        final_reply = "Укажите email покупателя в сообщении, чтобы проверить заказ."
                    elif not order_tool_verified:
                        final_reply = "Не удалось проверить заказ по базе данных. Пожалуйста, повторите запрос."
                pending = self.session_store.get_latest_pending_action(active_session_id)
                if (prepared_tool_payload and pending and
                    pending.action_id == prepared_tool_payload.get("action_id")):
                    if pending.action_type == "refund":
                        action_summary = (
                            f"Возврат по заказу {pending.order_id} на сумму "
                            f"{prepared_tool_payload['refund_amount']} ₽ подготовлен. "
                        )
                    else:
                        action_summary = f"Выдача сертификата по заказу {pending.order_id} подготовлена. "
                    final_reply = (
                        action_summary + str(prepared_tool_payload.get("message", "")) + " "
                        f"Для подтверждения отправьте ПОДТВЕРЖДАЮ {pending.action_id}. "
                        f"Для отмены отправьте ОТМЕНА {pending.action_id}. "
                        "Операция ещё не выполнена."
                    )
                final_reply = _hide_untrusted_reply_emails(
                    final_reply, self.session_store.get_user_email(active_session_id)
                )
                self.session_store.add_message(active_session_id, "assistant", final_reply)
                trace = self._finalize_trace(
                    trace_builder,
                    started_at,
                    "success",
                    confirmation_status="pending" if pending else "none",
                )
                return AgentResponse(
                    reply=final_reply,
                    session_id=active_session_id,
                    agent_version=self.agent_version,
                    mode=self.llm_adapter.mode,
                    model=self.llm_adapter.model_name,
                    status="success",
                    tool_calls_count=tool_calls_used,
                    tool_names=tool_names,
                    pending_action=pending,
                    prompt_tokens=trace_builder.prompt_tokens,
                    completion_tokens=trace_builder.completion_tokens,
                    total_tokens=trace_builder.total_tokens,
                    trace=trace,
                )

            if tool_calls_used >= self.max_steps:
                return self._return_limit_reached(
                    active_session_id, trace_builder, started_at, tool_calls_used, tool_names
                )

            assistant_tool_calls = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.name,
                        "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                    },
                }
                for tc in llm_response.tool_calls
            ]
            messages.append(
                {
                    "role": "assistant",
                    "content": llm_response.content,
                    "tool_calls": assistant_tool_calls,
                }
            )

            for tc in llm_response.tool_calls:
                if time.perf_counter() - started_at > MAX_REQUEST_TIME_SEC:
                    return self._return_limit_reached(
                        active_session_id, trace_builder, started_at, tool_calls_used, tool_names,
                        reason="Превышено время обработки запроса.",
                    )
                if tool_calls_used >= self.max_steps:
                    return self._return_limit_reached(
                        active_session_id, trace_builder, started_at, tool_calls_used, tool_names
                    )

                tool_started = time.perf_counter()
                tool_result, tool_meta = self.tool_registry.execute_with_meta(
                    tool_name=tc.name,
                    arguments=tc.arguments,
                    session_id=active_session_id,
                )
                tool_duration_ms = (time.perf_counter() - tool_started) * 1000.0
                if tool_duration_ms > MAX_TOOL_TIME_SEC * 1000:
                    tool_result = json.dumps({"ok": False, "error": "Превышено время выполнения инструмента."}, ensure_ascii=False)
                    tool_meta = {"ok": False, "error": "tool_timeout", "retrieval_hits": None}

                tool_calls_used += 1
                tool_names.append(tc.name)
                if tool_meta["ok"] and tc.name in ("prepare_refund", "prepare_certificate"):
                    try:
                        candidate = json.loads(tool_result)
                    except ValueError:
                        candidate = {}
                    if candidate.get("prepared") and candidate.get("action_id"):
                        prepared_tool_payload = candidate
                if tool_meta["ok"] and tc.name in {
                    "search_orders", "get_order_details", "check_refund", "prepare_refund",
                    "check_certificate", "prepare_certificate",
                }:
                    order_tool_verified = True
                trace_builder.record_tool_call(
                    step=tool_calls_used,
                    tool_name=tc.name,
                    arguments=tc.arguments,
                    ok=bool(tool_meta["ok"]),
                    duration_ms=tool_duration_ms,
                    error=tool_meta["error"],
                    retrieval_hits=tool_meta["retrieval_hits"],
                )
                if tool_meta["error"] == "tool_timeout":
                    reply = "Превышено время выполнения инструмента. Повторите запрос."
                    self.session_store.add_message(active_session_id, "assistant", reply)
                    trace = self._finalize_trace(trace_builder, started_at, "tool_timeout", "tool_timeout")
                    return AgentResponse(
                        reply=reply, session_id=active_session_id,
                        agent_version=self.agent_version, mode=self.llm_adapter.mode,
                        model=self.llm_adapter.model_name, status="tool_timeout",
                        tool_calls_count=tool_calls_used, tool_names=tool_names,
                        error="tool_timeout", trace=trace,
                    )
                if tool_meta["error"] and "email в аргументах модели" in tool_meta["error"]:
                    reply = (
                        "Для доступа к заказам укажите email покупателя в сообщении чата. "
                        "Запрос с другим email не выполнен."
                    )
                    self.session_store.add_message(active_session_id, "assistant", reply)
                    trace = self._finalize_trace(trace_builder, started_at, "access_denied", "email_context_mismatch")
                    return AgentResponse(
                        reply=reply, session_id=active_session_id,
                        agent_version=self.agent_version, mode=self.llm_adapter.mode,
                        model=self.llm_adapter.model_name, status="access_denied",
                        tool_calls_count=tool_calls_used, tool_names=tool_names,
                        trace=trace, error="email_context_mismatch",
                    )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": tool_result,
                    }
                )

    def _return_limit_reached(
        self,
        session_id: str,
        trace_builder: TraceBuilder,
        started_at: float,
        tool_calls_used: int,
        tool_names: list[str],
        reason: str | None = None,
    ) -> AgentResponse:
        limit_reply = reason or (
            f"Не удалось завершить обработку запроса: достигнут лимит в {self.max_steps} "
            "вызовов инструментов за один запрос. Пожалуйста, уточните задачу."
        )
        self.session_store.add_message(session_id, "assistant", limit_reply)
        pending = self.session_store.get_latest_pending_action(session_id)
        trace = self._finalize_trace(
            trace_builder,
            started_at,
            "limit_reached",
            error="max_steps_reached",
            confirmation_status="pending" if pending else "none",
        )
        return AgentResponse(
            reply=limit_reply,
            session_id=session_id,
            agent_version=self.agent_version,
            mode=self.llm_adapter.mode,
            model=self.llm_adapter.model_name,
            status="limit_reached",
            tool_calls_count=tool_calls_used,
            tool_names=tool_names,
            pending_action=pending,
            prompt_tokens=trace_builder.prompt_tokens,
            completion_tokens=trace_builder.completion_tokens,
            total_tokens=trace_builder.total_tokens,
            error="max_steps_reached",
            trace=trace,
        )

    def _handle_confirmation_command(
        self,
        command: str,
        action_id: str,
        raw_message: str,
        session_id: str,
        trace_builder: TraceBuilder,
        started_at: float,
    ) -> AgentResponse:
        """Серверная обработка ПОДТВЕРЖДАЮ / ОТМЕНА без участия LLM."""
        self.session_store.add_message(session_id, "user", raw_message)

        if command == "ОТМЕНА":
            try:
                cancelled = self.session_store.cancel_action(action_id, session_id)
                reply = (
                    f"Действие {cancelled.action_id} для заказа {cancelled.order_id} отменено. "
                    "Изменения в базу данных не вносились."
                )
                status = "confirmation_handled"
                conf_status = "cancelled"
                error = None
            except SessionActionError as exc:
                reply = str(exc)
                status = "confirmation_rejected"
                conf_status = "rejected"
                error = str(exc)

            self.session_store.add_message(session_id, "assistant", reply)
            trace = self._finalize_trace(
                trace_builder,
                started_at,
                status,
                error=error,
                confirmation_status=conf_status,
            )
            return AgentResponse(
                reply=reply,
                session_id=session_id,
                agent_version=self.agent_version,
                mode=self.llm_adapter.mode,
                model=self.llm_adapter.model_name,
                status=status,
                pending_action=self.session_store.get_latest_pending_action(session_id),
                error=error,
                trace=trace,
            )

        # Команда ПОДТВЕРЖДАЮ <action_id>.
        try:
            action = self.session_store.claim_action_for_confirmation(action_id, session_id)
        except SessionActionError as exc:
            stranded = self.session_store.get_pending_action(action_id)
            if (stranded and stranded.session_id == session_id and stranded.status == "processing"
                and stranded.resolved_at and
                (datetime.now(timezone.utc) - datetime.fromisoformat(stranded.resolved_at)).total_seconds() > 30
                and self.session_store.get_user_email(session_id) == stranded.email):
                if self.session_store.reconcile_action(action_id, session_id, self._action_applied(stranded)):
                    reply = f"Операция по заказу {stranded.order_id} уже отражена в базе данных. Повторное выполнение не требуется."
                    trace = self._finalize_trace(trace_builder, started_at, "confirmation_handled", confirmation_status="confirmed")
                    return AgentResponse(reply=reply, session_id=session_id, agent_version=self.agent_version, mode=self.llm_adapter.mode, model=self.llm_adapter.model_name, status="confirmation_handled", trace=trace)
            reply = str(exc)
            self.session_store.add_message(session_id, "assistant", reply)
            trace = self._finalize_trace(
                trace_builder,
                started_at,
                "confirmation_rejected",
                error=str(exc),
                confirmation_status="rejected",
            )
            return AgentResponse(
                reply=reply,
                session_id=session_id,
                agent_version=self.agent_version,
                mode=self.llm_adapter.mode,
                model=self.llm_adapter.model_name,
                status="confirmation_rejected",
                pending_action=self.session_store.get_latest_pending_action(session_id),
                error=str(exc),
                trace=trace,
            )

        if self.session_store.get_user_email(session_id) != action.email:
            self.session_store.finalize_action(action.action_id, session_id, "failed")
            reply = "Контекст покупателя изменился. Подготовьте операцию заново."
            trace = self._finalize_trace(trace_builder, started_at, "confirmation_rejected", "email_context_mismatch")
            return AgentResponse(
                reply=reply, session_id=session_id, agent_version=self.agent_version,
                mode=self.llm_adapter.mode, model=self.llm_adapter.model_name,
                status="confirmation_rejected", error="email_context_mismatch", trace=trace,
            )

        def perform() -> dict[str, Any]:
            with managed_connection(self.db_path) as conn:
                if action.action_type == "refund":
                    return execute_refund(
                        conn=conn, order_id=action.order_id, email=action.email,
                        reason=str(action.payload.get("reason", "Запрос покупателя")),
                        business_date=self.business_date,
                    )
                if action.action_type == "certificate":
                    return execute_certificate_issue(
                        conn=conn, order_id=action.order_id, email=action.email,
                        business_date=self.business_date,
                    )
                raise AppError(f"Неизвестный тип действия: {action.action_type}")

        try:
            result, state_saved = self.session_store.run_claimed_action(action, perform)
            if not state_saved:
                try:
                    self.session_store.reconcile_action(action.action_id, session_id, True)
                except Exception:
                    pass
            if action.action_type == "refund":
                reply = (
                    f"Возврат по заказу {result['order_id']} успешно оформлен и подтверждён "
                    f"в базе данных (ID возврата: {result['refund_id']}, сумма: "
                    f"{result['refund_amount']} ₽). Средства поступят на карту в течение "
                    f"{REFUND_TRANSFER_DAYS}."
                )
            else:
                reply = (
                    f"Сертификат по заказу {result['order_id']} успешно выпущен и сохранён "
                    f"в базе данных (ID сертификата: {result['certificate_id']}, дата выдачи: "
                    f"{result['created_at']})."
                )

            self.session_store.add_message(session_id, "assistant", reply)
            trace = self._finalize_trace(
                trace_builder,
                started_at,
                "confirmation_handled",
                confirmation_status="confirmed",
            )
            return AgentResponse(
                reply=reply,
                session_id=session_id,
                agent_version=self.agent_version,
                mode=self.llm_adapter.mode,
                model=self.llm_adapter.model_name,
                status="confirmation_handled",
                pending_action=self.session_store.get_latest_pending_action(session_id),
                trace=trace,
            )
        except Exception as exc:
            if self._action_applied(action):
                try:
                    self.session_store.reconcile_action(action.action_id, session_id, True)
                except Exception:
                    pass
                reply = f"Операция по заказу {action.order_id} подтверждена базой данных. Повторное выполнение не требуется."
                trace = self._finalize_trace(trace_builder, started_at, "confirmation_handled", confirmation_status="confirmed")
                return AgentResponse(reply=reply, session_id=session_id, agent_version=self.agent_version, mode=self.llm_adapter.mode, model=self.llm_adapter.model_name, status="confirmation_handled", trace=trace)
            reply = f"Не удалось выполнить подтверждённое действие: {exc}"
            self.session_store.add_message(session_id, "assistant", reply)
            trace = self._finalize_trace(
                trace_builder,
                started_at,
                "confirmation_failed",
                error=str(exc),
                confirmation_status="failed",
            )
            return AgentResponse(
                reply=reply,
                session_id=session_id,
                agent_version=self.agent_version,
                mode=self.llm_adapter.mode,
                model=self.llm_adapter.model_name,
                status="confirmation_failed",
                pending_action=self.session_store.get_latest_pending_action(session_id),
                error=str(exc),
                trace=trace,
            )


def create_agent(
    version: str,
    llm_adapter: BaseLLMAdapter,
    session_store: SessionStore,
    db_path: Path | str | None = None,
    rag: DocumentRAG | None = None,
    max_steps: int = MAX_AGENT_STEPS,
    business_date: date | None = None,
    trace_logger: TraceLogger | None = None,
) -> CourseSupportAgent:
    """Фабрика для явного выбора версии агента ('baseline' или 'improved') независимо от LLM."""
    normalized = version.strip().lower()
    if normalized == "baseline":
        return CourseSupportAgent(
            llm_adapter=llm_adapter,
            session_store=session_store,
            db_path=db_path,
            prompt_path=BASELINE_PROMPT_PATH,
            agent_version="baseline",
            enable_documents=False,
            document_search_fn=None,
            max_steps=max_steps,
            business_date=business_date,
            trace_logger=trace_logger,
        )
    if normalized == "improved":
        rag_engine = rag or DocumentRAG()
        return CourseSupportAgent(
            llm_adapter=llm_adapter,
            session_store=session_store,
            db_path=db_path,
            prompt_path=IMPROVED_PROMPT_PATH,
            agent_version="improved",
            enable_documents=True,
            document_search_fn=rag_engine.search_as_dicts,
            max_steps=max_steps,
            business_date=business_date,
            trace_logger=trace_logger,
        )
    raise ValueError(f"Неизвестная версия агента: {version!r}. Допустимы 'baseline' и 'improved'.")
