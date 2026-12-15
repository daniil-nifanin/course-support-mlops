"""Тесты инициализации SQLite, подключений, репозиториев и отката транзакций."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from app.config import DEFAULT_SQL_PATH, EXPECTED_TABLE_COUNTS, PROJECT_ROOT
from app.database import get_connection, managed_connection
from app.errors import DatabaseError
from app.repositories import (
    execute_refund,
    get_customer_by_email,
    get_order_details_for_email,
    get_orders_by_email,
    search_courses,
)
from scripts.init_db import init_database


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_init_database_counts_and_integrity(tmp_path: Path) -> None:
    db_path = tmp_path / "shop.db"
    counts = init_database(db_path=db_path, sql_path=DEFAULT_SQL_PATH)

    assert counts == EXPECTED_TABLE_COUNTS
    with managed_connection(db_path) as conn:
        assert conn.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
        assert [tuple(r) for r in conn.execute("PRAGMA integrity_check;").fetchall()] == [("ok",)]
        assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
        assert conn.execute("PRAGMA busy_timeout;").fetchone()[0] >= 1000


def test_init_database_requires_reset_to_overwrite(tmp_path: Path) -> None:
    db_path = tmp_path / "shop.db"
    init_database(db_path=db_path, sql_path=DEFAULT_SQL_PATH)

    # Помечаем копию базы, чтобы убедиться, что повторный запуск без --reset её не трогает.
    with managed_connection(db_path) as conn:
        conn.execute("UPDATE orders SET progress_pct = 42 WHERE id = 'A-102';")

    with pytest.raises(FileExistsError):
        init_database(db_path=db_path, sql_path=DEFAULT_SQL_PATH, reset=False)

    with managed_connection(db_path) as conn:
        row = conn.execute("SELECT progress_pct FROM orders WHERE id = 'A-102';").fetchone()
        assert row["progress_pct"] == 42

    # С явным reset=True база пересоздаётся из исходного скрипта.
    init_database(db_path=db_path, sql_path=DEFAULT_SQL_PATH, reset=True)
    with managed_connection(db_path) as conn:
        row = conn.execute("SELECT progress_pct FROM orders WHERE id = 'A-102';").fetchone()
        assert row["progress_pct"] == 10


def test_missing_database_raises_database_error(tmp_path: Path) -> None:
    missing = tmp_path / "missing.db"
    with pytest.raises(DatabaseError):
        get_connection(missing)
    assert not missing.exists()


def test_customer_orders_and_course_queries(tmp_path: Path) -> None:
    db_path = tmp_path / "shop.db"
    init_database(db_path=db_path, sql_path=DEFAULT_SQL_PATH)

    with managed_connection(db_path) as conn:
        customer = get_customer_by_email(conn, "  ANNA.BELOVA@EXAMPLE.COM ")
        assert customer is not None
        assert customer["email"] == "anna.belova@example.com"

        orders = get_orders_by_email(conn, "anna.belova@example.com")
        assert len(orders) > 0
        assert all(o["customer_email"] == "anna.belova@example.com" for o in orders)

        details = get_order_details_for_email(conn, "a-102", "boris.kovalev@example.com")
        assert details is not None
        assert details["id"] == "A-102"
        assert details["amount"] == 8900

        ml_courses = search_courses(conn, query="машин")
        assert len(ml_courses) == 1
        assert ml_courses[0]["title"] == "Машинное обучение"

        open_courses = search_courses(conn, status="open")
        assert {c["id"] for c in open_courses} == {9, 10}


def test_refund_transaction_rolls_back_on_error(tmp_path: Path) -> None:
    db_path = tmp_path / "shop.db"
    init_database(db_path=db_path, sql_path=DEFAULT_SQL_PATH)

    with managed_connection(db_path) as conn:
        # Имитируем сбой на втором шаге транзакции (обновление orders) через триггер SQLite.
        conn.execute(
            """
            CREATE TRIGGER fail_orders_update
            BEFORE UPDATE ON orders
            BEGIN
                SELECT RAISE(ABORT, 'simulated failure on orders update');
            END;
            """
        )

        with pytest.raises(DatabaseError):
            execute_refund(conn, "A-107", "anna.belova@example.com")

        # Убеждаемся, что вставка в refunds тоже откатилась, а статус заказа не изменился.
        refund = conn.execute("SELECT * FROM refunds WHERE order_id = 'A-107';").fetchone()
        order = conn.execute("SELECT status FROM orders WHERE id = 'A-107';").fetchone()
        assert refund is None
        assert order["status"] == "paid"


def test_original_teacher_files_match_copies() -> None:
    assert _sha256(PROJECT_ROOT / "shop.sql") == _sha256(PROJECT_ROOT / "data" / "shop.sql")
    assert _sha256(PROJECT_ROOT / "rules.md") == _sha256(PROJECT_ROOT / "docs" / "rules.md")
    assert _sha256(PROJECT_ROOT / "courses.md") == _sha256(PROJECT_ROOT / "docs" / "courses.md")
