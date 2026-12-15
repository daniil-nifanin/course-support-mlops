"""Тесты SessionStore: сессии, история, TTL подтверждений, отмена и одноразовость."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.errors import SessionActionError
from app.session_store import SessionStore, parse_confirmation_command


def test_session_isolation_and_bounded_history(tmp_path: Path) -> None:
    store = SessionStore(db_path=tmp_path / "app_state.db", max_history_messages=4)
    s1 = store.get_or_create_session()
    s2 = store.get_or_create_session()
    assert s1 != s2

    for i in range(6):
        store.add_message(s1, "user", f"u{i}")
    store.add_message(s2, "user", "other-session-msg")

    h1 = store.get_history(s1)
    h2 = store.get_history(s2)
    assert [m["content"] for m in h1] == ["u2", "u3", "u4", "u5"]
    assert [m["content"] for m in h2] == ["other-session-msg"]


def test_parse_confirmation_commands() -> None:
    assert parse_confirmation_command("ПОДТВЕРЖДАЮ abc_123-XYZ") == ("ПОДТВЕРЖДАЮ", "abc_123-XYZ")
    assert parse_confirmation_command("  отмена   token_99 ") == ("ОТМЕНА", "token_99")
    assert parse_confirmation_command("Подтверждаю возврат без кода") is None


def test_action_session_binding_expiration_cancel_and_one_time_use(tmp_path: Path) -> None:
    store = SessionStore(db_path=tmp_path / "app_state.db", action_ttl_minutes=10)
    t0 = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    s1 = store.get_or_create_session(now=t0)
    s2 = store.get_or_create_session(now=t0)

    action = store.create_pending_action(
        session_id=s1,
        action_type="refund",
        order_id="A-107",
        email="anna.belova@example.com",
        payload={"refund_amount": 7920},
        now=t0,
    )
    assert len(action.action_id) >= 12

    # Чужая сессия не может подтвердить или отменить действие.
    with pytest.raises(SessionActionError):
        store.claim_action_for_confirmation(action.action_id, s2, now=t0 + timedelta(minutes=1))
    with pytest.raises(SessionActionError):
        store.cancel_action(action.action_id, s2, now=t0 + timedelta(minutes=1))

    # Истёкшее действие (через 11 минут) отклоняется.
    with pytest.raises(SessionActionError):
        store.claim_action_for_confirmation(action.action_id, s1, now=t0 + timedelta(minutes=11))
    expired = store.get_pending_action(action.action_id)
    assert expired is not None and expired.status == "expired"

    # Новое действие: успешная отмена и запрет повторного подтверждения.
    action2 = store.create_pending_action(
        session_id=s1,
        action_type="certificate",
        order_id="A-105",
        email="anna.belova@example.com",
        now=t0,
    )
    cancelled = store.cancel_action(action2.action_id, s1, now=t0 + timedelta(minutes=2))
    assert cancelled.status == "cancelled"
    with pytest.raises(SessionActionError):
        store.claim_action_for_confirmation(action2.action_id, s1, now=t0 + timedelta(minutes=3))

    # Новое действие: одноразовое подтверждение.
    action3 = store.create_pending_action(
        session_id=s1,
        action_type="refund",
        order_id="A-107",
        email="anna.belova@example.com",
        now=t0,
    )
    claimed = store.claim_action_for_confirmation(action3.action_id, s1, now=t0 + timedelta(minutes=2))
    assert claimed.status == "processing"
    store.finalize_action(action3.action_id, s1, "confirmed", now=t0 + timedelta(minutes=2))
    with pytest.raises(SessionActionError):
        store.claim_action_for_confirmation(action3.action_id, s1, now=t0 + timedelta(minutes=3))
