"""Подключение к SQLite, управление соединениями и явными транзакциями."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.config import DEFAULT_DB_PATH, SQLITE_BUSY_TIMEOUT_MS
from app.errors import DatabaseError


def get_connection(
    db_path: Path | str | None = None,
    busy_timeout_ms: int = SQLITE_BUSY_TIMEOUT_MS,
) -> sqlite3.Connection:
    """Открывает соединение с SQLite, включает foreign_keys и настраивает busy_timeout.

    Для файловых баз проверяет наличие файла, чтобы sqlite3.connect не создавал
    случайно пустую базу по ошибочному пути.
    """
    target = DEFAULT_DB_PATH if db_path is None else db_path
    target_str = str(target)

    if target_str != ":memory:":
        path_obj = Path(target_str)
        if not path_obj.exists():
            raise DatabaseError(
                f"Файл базы данных не найден: {path_obj}. "
                "Сначала выполните scripts/init_db.py."
            )

    try:
        # isolation_level=None отключает неявный автозапуск транзакций в Python,
        # чтобы мы могли явно управлять BEGIN / COMMIT / ROLLBACK.
        conn = sqlite3.connect(
            target_str,
            timeout=busy_timeout_ms / 1000.0,
            isolation_level=None,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)};")
        return conn
    except sqlite3.Error as exc:
        raise DatabaseError(f"Не удалось подключиться к SQLite: {exc}") from exc


@contextmanager
def managed_connection(
    db_path: Path | str | None = None,
    busy_timeout_ms: int = SQLITE_BUSY_TIMEOUT_MS,
) -> Iterator[sqlite3.Connection]:
    """Контекстный менеджер, гарантирующий корректное закрытие соединения."""
    conn = get_connection(db_path=db_path, busy_timeout_ms=busy_timeout_ms)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Явная атомарная транзакция SQLite с автоматическим ROLLBACK при ошибке."""
    if conn.in_transaction:
        # Если транзакция уже была начата выше по стеку, не открываем вложенную.
        yield conn
        return

    try:
        conn.execute("BEGIN IMMEDIATE;")
    except sqlite3.Error as exc:
        raise DatabaseError(f"Не удалось начать транзакцию: {exc}") from exc

    try:
        yield conn
        conn.execute("COMMIT;")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise
