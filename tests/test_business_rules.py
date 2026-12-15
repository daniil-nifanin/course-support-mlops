"""Тесты бизнес-правил возвратов, сертификатов, граничных условий и целостности."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.business_rules import (
    check_certificate_eligibility,
    check_refund_eligibility,
)
from app.config import BUSINESS_DATE, DEFAULT_SQL_PATH
from app.database import managed_connection
from app.errors import BusinessRuleError, DataIntegrityError
from app.repositories import (
    execute_certificate_issue,
    execute_refund,
    get_certificate_by_order_id,
    get_order_details_for_email,
    get_refund_by_order_id,
)
from scripts.init_db import init_database


def _create_temp_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "shop.db"
    init_database(db_path=db_path, sql_path=DEFAULT_SQL_PATH)
    return db_path


def test_business_date_is_fixed() -> None:
    assert BUSINESS_DATE.isoformat() == "2026-12-15"


def test_real_refund_cases_from_source_db(tmp_path: Path) -> None:
    db_path = _create_temp_db(tmp_path)
    with managed_connection(db_path) as conn:
        # A-107: будущий курс, оплачен со скидкой 7920 (цена курса 9900).
        o107 = get_order_details_for_email(conn, "A-107", "anna.belova@example.com")
        d107 = check_refund_eligibility(
            o107,
            refund=get_refund_by_order_id(conn, "A-107"),
            certificate=get_certificate_by_order_id(conn, "A-107"),
        )
        assert d107.allowed is True
        assert d107.refund_amount == 7920

        # A-144: начавшийся курс, оплачен 2026-12-06, прогресс 19%, сумма 8010.
        o144 = get_order_details_for_email(conn, "A-144", "ivan.fedorov@example.com")
        d144 = check_refund_eligibility(
            o144,
            refund=get_refund_by_order_id(conn, "A-144"),
            certificate=get_certificate_by_order_id(conn, "A-144"),
        )
        assert d144.allowed is True
        assert d144.refund_amount == 8010

        # A-103: начавшийся курс, прогресс 20%, но оплата 2026-09-10 (до 1 декабря).
        o103 = get_order_details_for_email(conn, "A-103", "boris.kim@example.com")
        d103 = check_refund_eligibility(
            o103,
            refund=get_refund_by_order_id(conn, "A-103"),
            certificate=get_certificate_by_order_id(conn, "A-103"),
        )
        assert d103.allowed is False
        assert d103.refund_amount == 0

        # A-109: отменённый заказ.
        o109 = get_order_details_for_email(conn, "A-109", "anna.belova@example.com")
        d109 = check_refund_eligibility(
            o109,
            refund=get_refund_by_order_id(conn, "A-109"),
            certificate=get_certificate_by_order_id(conn, "A-109"),
        )
        assert d109.allowed is False
        assert d109.rule_code == "ORDER_CANCELLED"

        # A-101: уже возвращённый заказ.
        o101 = get_order_details_for_email(conn, "A-101", "boris.kovalev@example.com")
        d101 = check_refund_eligibility(
            o101,
            refund=get_refund_by_order_id(conn, "A-101"),
            certificate=get_certificate_by_order_id(conn, "A-101"),
        )
        assert d101.allowed is False
        assert d101.rule_code == "ALREADY_REFUNDED"


def test_real_certificate_cases_from_source_db(tmp_path: Path) -> None:
    db_path = _create_temp_db(tmp_path)
    with managed_connection(db_path) as conn:
        # A-110: сертификат уже выдан 2026-08-01.
        o110 = get_order_details_for_email(conn, "A-110", "boris.kim@example.com")
        c110 = check_certificate_eligibility(
            o110,
            refund=get_refund_by_order_id(conn, "A-110"),
            certificate=get_certificate_by_order_id(conn, "A-110"),
        )
        assert c110.allowed is False
        assert c110.already_issued is True
        assert c110.issued_at == "2026-08-01"
        assert "2026-08-01" in c110.reason

        # A-105: прогресс 85%, можно выдать.
        o105 = get_order_details_for_email(conn, "A-105", "anna.belova@example.com")
        c105 = check_certificate_eligibility(
            o105,
            refund=get_refund_by_order_id(conn, "A-105"),
            certificate=get_certificate_by_order_id(conn, "A-105"),
        )
        assert c105.allowed is True

        # A-108: прогресс 79%, отказ.
        o108 = get_order_details_for_email(conn, "A-108", "anna.belova@example.com")
        c108 = check_certificate_eligibility(
            o108,
            refund=get_refund_by_order_id(conn, "A-108"),
            certificate=get_certificate_by_order_id(conn, "A-108"),
        )
        assert c108.allowed is False


def test_boundary_conditions_on_temp_db(tmp_path: Path) -> None:
    db_path = _create_temp_db(tmp_path)
    with managed_connection(db_path) as conn:
        # Граница 1: прогресс ровно 30% при оплате >= 2026-12-01 -> отказ.
        conn.execute("UPDATE orders SET progress_pct = 30 WHERE id = 'A-144';")
        o_p30 = get_order_details_for_email(conn, "A-144", "ivan.fedorov@example.com")
        d_p30 = check_refund_eligibility(o_p30)
        assert d_p30.allowed is False

        # Граница 2: оплата ровно 2026-12-01 при прогрессе < 30% -> разрешено.
        conn.execute("UPDATE orders SET progress_pct = 29, created_at = '2026-12-01' WHERE id = 'A-144';")
        o_dec1 = get_order_details_for_email(conn, "A-144", "ivan.fedorov@example.com")
        d_dec1 = check_refund_eligibility(o_dec1)
        assert d_dec1.allowed is True
        assert d_dec1.refund_amount == 8010

        # Граница 3: прогресс ровно 80% -> сертификат разрешён.
        conn.execute("UPDATE orders SET progress_pct = 80 WHERE id = 'A-108';")
        o_p80 = get_order_details_for_email(conn, "A-108", "anna.belova@example.com")
        c_p80 = check_certificate_eligibility(o_p80)
        assert c_p80.allowed is True


def test_execute_refund_and_prevent_double_refund(tmp_path: Path) -> None:
    db_path = _create_temp_db(tmp_path)
    with managed_connection(db_path) as conn:
        result = execute_refund(conn, "A-107", "anna.belova@example.com", reason="Передумала")
        assert result["order_id"] == "A-107"
        assert result["refund_amount"] == 7920
        assert result["status"] == "refunded"

        with pytest.raises(BusinessRuleError):
            execute_refund(conn, "A-107", "anna.belova@example.com")


def test_execute_certificate_and_prevent_duplicate(tmp_path: Path) -> None:
    db_path = _create_temp_db(tmp_path)
    with managed_connection(db_path) as conn:
        result = execute_certificate_issue(conn, "A-105", "anna.belova@example.com")
        assert result["order_id"] == "A-105"
        assert result["created_at"] == "2026-12-15"

        with pytest.raises(BusinessRuleError):
            execute_certificate_issue(conn, "A-105", "anna.belova@example.com")


def test_integrity_contradictions_block_operations(tmp_path: Path) -> None:
    db_path = _create_temp_db(tmp_path)
    with managed_connection(db_path) as conn:
        # Искусственное противоречие: статус paid, но запись в refunds уже существует.
        conn.execute(
            "INSERT INTO refunds (order_id, amount, created_at, reason) "
            "VALUES ('A-107', 7920, '2026-12-14', 'test');"
        )
        with pytest.raises(DataIntegrityError):
            execute_refund(conn, "A-107", "anna.belova@example.com")

        # Искусственное противоречие: статус refunded, но строки в refunds нет.
        conn.execute("UPDATE orders SET status = 'refunded' WHERE id = 'A-105';")
        with pytest.raises(DataIntegrityError):
            execute_refund(conn, "A-105", "anna.belova@example.com")

        # Искусственное противоречие: отменённый заказ, но сертификат уже записан.
        conn.execute("INSERT INTO certificates (order_id, created_at) VALUES ('A-109', '2026-12-10');")
        with pytest.raises(DataIntegrityError):
            execute_certificate_issue(conn, "A-109", "anna.belova@example.com")


def test_certificate_history_can_remain_after_permitted_future_course_refund(tmp_path: Path) -> None:
    db_path = _create_temp_db(tmp_path)
    with managed_connection(db_path) as conn:
        conn.execute("UPDATE orders SET progress_pct=85 WHERE id='A-107'")
        issued = execute_certificate_issue(conn, "A-107", "anna.belova@example.com")
        refunded = execute_refund(conn, "A-107", "anna.belova@example.com")
        assert issued["order_id"] == refunded["order_id"] == "A-107"
        assert conn.execute("SELECT COUNT(*) FROM certificates WHERE order_id='A-107'").fetchone()[0] == 1
        assert conn.execute("SELECT status FROM orders WHERE id='A-107'").fetchone()[0] == "refunded"
