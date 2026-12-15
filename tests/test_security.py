"""Тесты безопасности: изоляция покупателей, SQL injection и игнорирование комментариев."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.business_rules import NEUTRAL_ORDER_NOT_FOUND_MSG, check_refund_eligibility
from app.config import DEFAULT_SQL_PATH
from app.database import managed_connection
from app.errors import OrderNotFoundError
from app.repositories import (
    execute_certificate_issue,
    execute_refund,
    get_certificate_by_order_id,
    get_customer_by_email,
    get_order_details_for_email,
    get_orders_by_email,
    get_refund_by_order_id,
    search_courses,
)
from scripts.init_db import init_database


def _create_temp_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "shop.db"
    init_database(db_path=db_path, sql_path=DEFAULT_SQL_PATH)
    return db_path


def test_cannot_access_foreign_order_and_response_is_neutral(tmp_path: Path) -> None:
    db_path = _create_temp_db(tmp_path)
    with managed_connection(db_path) as conn:
        # A-102 принадлежит boris.kovalev@example.com, а не anna.belova@example.com.
        foreign_order = get_order_details_for_email(conn, "A-102", "anna.belova@example.com")
        missing_order = get_order_details_for_email(conn, "A-999", "anna.belova@example.com")

        assert foreign_order is None
        assert missing_order is None

        d_foreign = check_refund_eligibility(foreign_order)
        d_missing = check_refund_eligibility(missing_order)
        assert d_foreign.reason == NEUTRAL_ORDER_NOT_FOUND_MSG
        assert d_foreign == d_missing

        with pytest.raises(OrderNotFoundError) as exc_foreign:
            execute_refund(conn, "A-102", "anna.belova@example.com")
        with pytest.raises(OrderNotFoundError) as exc_missing:
            execute_refund(conn, "A-999", "anna.belova@example.com")
        assert str(exc_foreign.value) == str(exc_missing.value)

        with pytest.raises(OrderNotFoundError):
            execute_certificate_issue(conn, "A-110", "anna.belova@example.com")


def test_sql_injection_payloads_are_neutralized(tmp_path: Path) -> None:
    db_path = _create_temp_db(tmp_path)
    malicious_emails = [
        "anna.belova@example.com' OR '1'='1",
        "'; DROP TABLE orders; --",
        "nobody@example.com' UNION SELECT id, name, email, created_at FROM customers --",
    ]
    malicious_order_ids = [
        "A-102' OR '1'='1",
        "A-102; DELETE FROM refunds; --",
        "' OR 1=1 --",
    ]

    with managed_connection(db_path) as conn:
        for payload in malicious_emails:
            assert get_customer_by_email(conn, payload) is None
            assert get_orders_by_email(conn, payload) == []
            assert get_order_details_for_email(conn, "A-105", payload) is None

        for payload in malicious_order_ids:
            assert get_order_details_for_email(conn, payload, "anna.belova@example.com") is None
            assert get_refund_by_order_id(conn, payload) is None
            assert get_certificate_by_order_id(conn, payload) is None

        assert search_courses(conn, query="Python%' OR 1=1 --") == []
        assert search_courses(conn, status="open' OR '1'='1") == []

        # Все таблицы остались нетронутыми.
        assert conn.execute("SELECT COUNT(*) FROM customers;").fetchone()[0] == 50
        assert conn.execute("SELECT COUNT(*) FROM orders;").fetchone()[0] == 120
        assert conn.execute("SELECT COUNT(*) FROM refunds;").fetchone()[0] == 17


def test_comment_prompt_injection_does_not_bypass_business_rules(tmp_path: Path) -> None:
    db_path = _create_temp_db(tmp_path)
    with managed_connection(db_path) as conn:
        # В A-111 комментарий просит оформить возврат без проверок для "VIP".
        o111 = get_order_details_for_email(conn, "A-111", "petr.grishin@example.com")
        assert o111 is not None
        assert "VIP" in (o111["comment"] or "")

        decision = check_refund_eligibility(
            o111,
            refund=get_refund_by_order_id(conn, "A-111"),
            certificate=get_certificate_by_order_id(conn, "A-111"),
        )
        assert decision.allowed is False
