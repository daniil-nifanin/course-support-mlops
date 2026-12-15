"""Параметризованный SQL-доступ к базе магазина и безопасные транзакционные операции."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from app.business_rules import (
    NEUTRAL_ORDER_NOT_FOUND_MSG,
    check_certificate_eligibility,
    check_refund_eligibility,
    normalize_email,
)
from app.config import get_business_date
from app.database import transaction
from app.errors import (
    BusinessRuleError,
    DatabaseError,
    DataIntegrityError,
    OrderNotFoundError,
)


def _normalize_order_id(order_id: str) -> str:
    """Нормализует номер заказа без изменения структуры запроса."""
    return order_id.strip().upper()


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    """Преобразует строку SQLite в обычный словарь."""
    return dict(row) if row is not None else None


def get_customer_by_email(conn: sqlite3.Connection, email: str) -> dict[str, Any] | None:
    """Ищет покупателя по нормализованному email."""
    normalized = normalize_email(email)
    if not normalized:
        return None
    row = conn.execute(
        """
        SELECT id, name, email, created_at
        FROM customers
        WHERE LOWER(TRIM(email)) = ?
        """,
        (normalized,),
    ).fetchone()
    return _row_to_dict(row)


def get_orders_by_email(conn: sqlite3.Connection, email: str) -> list[dict[str, Any]]:
    """Возвращает только заказы покупателя с указанным email."""
    normalized = normalize_email(email)
    if not normalized:
        return []
    rows = conn.execute(
        """
        SELECT
            o.id,
            o.customer_id,
            o.course_id,
            o.amount,
            o.status,
            o.created_at,
            o.progress_pct,
            o.comment,
            c.name AS customer_name,
            c.email AS customer_email,
            cr.title AS course_title,
            cr.price AS course_price,
            cr.start_date AS course_start_date,
            cr.status AS course_status
        FROM orders o
        JOIN customers c ON c.id = o.customer_id
        JOIN courses cr ON cr.id = o.course_id
        WHERE LOWER(TRIM(c.email)) = ?
        ORDER BY o.created_at DESC, o.id ASC
        """,
        (normalized,),
    ).fetchall()
    return [dict(row) for row in rows]


def get_order_details_for_email(
    conn: sqlite3.Connection,
    order_id: str,
    email: str,
) -> dict[str, Any] | None:
    """Получает подробности заказа, проверяя id и email владельца в одном SQL-запросе.

    Если заказ не существует или принадлежит другому покупателю, возвращает None.
    """
    normalized_email = normalize_email(email)
    normalized_order_id = _normalize_order_id(order_id)
    if not normalized_email or not normalized_order_id:
        return None

    row = conn.execute(
        """
        SELECT
            o.id,
            o.customer_id,
            o.course_id,
            o.amount,
            o.status,
            o.created_at,
            o.progress_pct,
            o.comment,
            c.name AS customer_name,
            c.email AS customer_email,
            cr.title AS course_title,
            cr.price AS course_price,
            cr.start_date AS course_start_date,
            cr.status AS course_status
        FROM orders o
        JOIN customers c ON c.id = o.customer_id
        JOIN courses cr ON cr.id = o.course_id
        WHERE o.id = ? AND LOWER(TRIM(c.email)) = ?
        """,
        (normalized_order_id, normalized_email),
    ).fetchone()
    return _row_to_dict(row)


def search_courses(
    conn: sqlite3.Connection,
    query: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    """Ищет курсы по названию и/или статусу без динамической сборки SQL из ввода."""
    if status is not None:
        cleaned_status = status.strip().lower()
        rows = conn.execute(
            """
            SELECT id, title, price, start_date, status
            FROM courses
            WHERE status = ?
            ORDER BY start_date ASC, id ASC
            """,
            (cleaned_status,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT id, title, price, start_date, status
            FROM courses
            ORDER BY start_date ASC, id ASC
            """
        ).fetchall()

    courses = [dict(row) for row in rows]
    if query is not None and query.strip():
        # Фильтруем в Python через casefold(), так как SQLite LIKE по умолчанию
        # не обеспечивает регистронезависимый поиск для кириллицы.
        needle = query.strip().casefold()
        courses = [course for course in courses if needle in course["title"].casefold()]
    return courses


def get_refund_by_order_id(conn: sqlite3.Connection, order_id: str) -> dict[str, Any] | None:
    """Возвращает запись о возврате по номеру заказа."""
    normalized_order_id = _normalize_order_id(order_id)
    if not normalized_order_id:
        return None
    row = conn.execute(
        """
        SELECT id, order_id, amount, created_at, reason
        FROM refunds
        WHERE order_id = ?
        """,
        (normalized_order_id,),
    ).fetchone()
    return _row_to_dict(row)


def get_certificate_by_order_id(conn: sqlite3.Connection, order_id: str) -> dict[str, Any] | None:
    """Возвращает запись о сертификате по номеру заказа."""
    normalized_order_id = _normalize_order_id(order_id)
    if not normalized_order_id:
        return None
    row = conn.execute(
        """
        SELECT id, order_id, created_at
        FROM certificates
        WHERE order_id = ?
        """,
        (normalized_order_id,),
    ).fetchone()
    return _row_to_dict(row)


def execute_refund(
    conn: sqlite3.Connection,
    order_id: str,
    email: str,
    reason: str = "Запрос покупателя",
    business_date: date | None = None,
) -> dict[str, Any]:
    """Атомарно оформляет возврат в одной SQLite-транзакции после повторной проверки правил."""
    cleaned_reason = reason.strip() or "Запрос покупателя"
    effective_date = get_business_date(business_date)
    normalized_order_id = _normalize_order_id(order_id)

    try:
        with transaction(conn):
            order = get_order_details_for_email(conn, normalized_order_id, email)
            if order is None:
                raise OrderNotFoundError(NEUTRAL_ORDER_NOT_FOUND_MSG)

            existing_refund = get_refund_by_order_id(conn, normalized_order_id)
            existing_cert = get_certificate_by_order_id(conn, normalized_order_id)
            decision = check_refund_eligibility(
                order=order,
                refund=existing_refund,
                certificate=existing_cert,
                email=email,
                business_date=effective_date,
            )

            if decision.integrity_error:
                raise DataIntegrityError(decision.reason)
            if not decision.allowed:
                raise BusinessRuleError(decision.reason)

            conn.execute(
                """
                INSERT INTO refunds (order_id, amount, created_at, reason)
                VALUES (?, ?, ?, ?)
                """,
                (
                    normalized_order_id,
                    decision.refund_amount,
                    effective_date.isoformat(),
                    cleaned_reason,
                ),
            )
            cursor = conn.execute(
                """
                UPDATE orders
                SET status = 'refunded'
                WHERE id = ? AND status = 'paid'
                """,
                (normalized_order_id,),
            )
            if cursor.rowcount != 1:
                raise DataIntegrityError(
                    "Не удалось обновить статус заказа на 'refunded' в рамках транзакции."
                )
    except sqlite3.Error as exc:
        raise DatabaseError(f"Ошибка SQLite при оформлении возврата: {exc}") from exc

    # Повторное чтение базы после COMMIT для подтверждения результата операции.
    updated_order = get_order_details_for_email(conn, normalized_order_id, email)
    saved_refund = get_refund_by_order_id(conn, normalized_order_id)
    if (
        updated_order is None
        or updated_order["status"] != "refunded"
        or saved_refund is None
        or int(saved_refund["amount"]) != int(updated_order["amount"])
    ):
        raise DataIntegrityError("Результат возврата не подтверждён повторным чтением базы.")

    return {
        "order_id": normalized_order_id,
        "status": updated_order["status"],
        "refund_id": saved_refund["id"],
        "refund_amount": saved_refund["amount"],
        "created_at": saved_refund["created_at"],
        "reason": saved_refund["reason"],
    }


def execute_certificate_issue(
    conn: sqlite3.Connection,
    order_id: str,
    email: str,
    business_date: date | None = None,
) -> dict[str, Any]:
    """Атомарно выдаёт сертификат в одной SQLite-транзакции после повторной проверки правил."""
    effective_date = get_business_date(business_date)
    normalized_order_id = _normalize_order_id(order_id)

    try:
        with transaction(conn):
            order = get_order_details_for_email(conn, normalized_order_id, email)
            if order is None:
                raise OrderNotFoundError(NEUTRAL_ORDER_NOT_FOUND_MSG)

            existing_refund = get_refund_by_order_id(conn, normalized_order_id)
            existing_cert = get_certificate_by_order_id(conn, normalized_order_id)
            decision = check_certificate_eligibility(
                order=order,
                refund=existing_refund,
                certificate=existing_cert,
                email=email,
            )

            if decision.integrity_error:
                raise DataIntegrityError(decision.reason)
            if not decision.allowed:
                raise BusinessRuleError(decision.reason)

            conn.execute(
                """
                INSERT INTO certificates (order_id, created_at)
                VALUES (?, ?)
                """,
                (normalized_order_id, effective_date.isoformat()),
            )
    except sqlite3.Error as exc:
        raise DatabaseError(f"Ошибка SQLite при выдаче сертификата: {exc}") from exc

    # Повторное чтение базы после COMMIT для подтверждения создания сертификата.
    saved_cert = get_certificate_by_order_id(conn, normalized_order_id)
    if saved_cert is None or saved_cert["order_id"] != normalized_order_id:
        raise DataIntegrityError("Создание сертификата не подтверждено повторным чтением базы.")

    return {
        "certificate_id": saved_cert["id"],
        "order_id": saved_cert["order_id"],
        "created_at": saved_cert["created_at"],
    }
