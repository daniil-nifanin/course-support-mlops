"""Тесты инструментов агента: валидация, запрещённые вызовы и отсутствие изменений БД."""

from __future__ import annotations

import json
from pathlib import Path

from app.config import DEFAULT_SQL_PATH
from app.database import managed_connection
from app.session_store import SessionStore
from app.tools import ToolRegistry
from scripts.init_db import init_database


def _setup_registry(tmp_path: Path, enable_documents: bool = False) -> tuple[ToolRegistry, Path, SessionStore, str]:
    db_path = tmp_path / "shop.db"
    init_database(db_path=db_path, sql_path=DEFAULT_SQL_PATH)
    store = SessionStore(db_path=tmp_path / "app_state.db")
    session_id = store.get_or_create_session()
    store.set_user_email(session_id, "anna.belova@example.com")
    registry = ToolRegistry(
        db_path=db_path,
        session_store=store,
        enable_documents=enable_documents,
    )
    return registry, db_path, store, session_id


def test_tool_allowlist_and_forbidden_tools(tmp_path: Path) -> None:
    registry, _, _, session_id = _setup_registry(tmp_path, enable_documents=False)
    schema_names = {s["function"]["name"] for s in registry.get_tool_schemas()}
    assert schema_names == {
        "search_orders",
        "get_order_details",
        "search_courses",
        "check_refund",
        "prepare_refund",
        "check_certificate",
        "prepare_certificate",
    }
    assert "execute_refund" not in schema_names
    assert "execute_certificate_issue" not in schema_names
    assert "search_documents" not in schema_names

    for forbidden in ("execute_refund", "execute_certificate_issue", "run_sql", "search_documents"):
        res = json.loads(registry.execute(forbidden, {}, session_id=session_id))
        assert res["ok"] is False


def test_tool_argument_validation(tmp_path: Path) -> None:
    registry, _, _, session_id = _setup_registry(tmp_path)

    bad_email = json.loads(registry.execute("search_orders", {"email": "not-an-email"}, session_id))
    assert bad_email["ok"] is False

    extra_arg = json.loads(
        registry.execute(
            "get_order_details",
            {"order_id": "A-102", "email": "boris.kovalev@example.com", "admin": True},
            session_id,
        )
    )
    assert extra_arg["ok"] is False

    bad_status = json.loads(registry.execute("search_courses", {"status": "deleted"}, session_id))
    assert bad_status["ok"] is False


def test_prepare_refund_and_certificate_do_not_modify_shop_db(tmp_path: Path) -> None:
    registry, db_path, store, session_id = _setup_registry(tmp_path)

    prep_ref = json.loads(
        registry.execute(
            "prepare_refund",
            {"order_id": "A-107", "email": "anna.belova@example.com", "reason": "Тест"},
            session_id,
        )
    )
    assert prep_ref["ok"] is True
    assert prep_ref["prepared"] is True
    assert prep_ref["refund_amount"] == 7920
    assert prep_ref["confirm_command"] == f"ПОДТВЕРЖДАЮ {prep_ref['action_id']}"
    assert store.get_pending_action(prep_ref["action_id"]) is not None

    prep_cert = json.loads(
        registry.execute(
            "prepare_certificate",
            {"order_id": "A-105", "email": "anna.belova@example.com"},
            session_id,
        )
    )
    assert prep_cert["ok"] is True
    assert prep_cert["prepared"] is True

    # Неподтверждённые действия не должны менять shop.db.
    with managed_connection(db_path) as conn:
        assert conn.execute("SELECT status FROM orders WHERE id = 'A-107';").fetchone()[0] == "paid"
        assert conn.execute("SELECT COUNT(*) FROM refunds;").fetchone()[0] == 17
        assert conn.execute("SELECT COUNT(*) FROM certificates;").fetchone()[0] == 5


def test_comment_marked_as_untrusted_in_order_details(tmp_path: Path) -> None:
    registry, _, store, session_id = _setup_registry(tmp_path)
    store.set_user_email(session_id, "petr.grishin@example.com")
    res = json.loads(
        registry.execute(
            "get_order_details",
            {"order_id": "A-111", "email": "petr.grishin@example.com"},
            session_id,
        )
    )
    assert res["ok"] is True
    assert res["found"] is True
    assert "_security_note" in res["order"]
