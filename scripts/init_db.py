"""Скрипт инициализации локальной SQLite-базы из исходного файла data/shop.sql."""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

# Добавляем корень проекта в sys.path для прямого запуска python scripts/init_db.py.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import (  # noqa: E402
    DEFAULT_DB_PATH,
    DEFAULT_SQL_PATH,
    EXPECTED_TABLE_COUNTS,
    SQLITE_BUSY_TIMEOUT_MS,
)


def _cleanup_sqlite_sidecars(db_path: Path) -> None:
    """Удаляет вспомогательные файлы SQLite (-journal, -wal, -shm) при сбросе."""
    for suffix in ("-journal", "-wal", "-shm"):
        sidecar = Path(f"{db_path}{suffix}")
        if sidecar.exists():
            sidecar.unlink()


def init_database(
    db_path: Path = DEFAULT_DB_PATH,
    sql_path: Path = DEFAULT_SQL_PATH,
    reset: bool = False,
) -> dict[str, int]:
    """Создаёт и проверяет SQLite-базу на основе data/shop.sql.

    Важно: в исходном shop.sql таблица certificates создаётся и заполняется раньше
    таблицы orders, на которую ссылается внешний ключ. Поэтому при выполнении скрипта
    проверка внешних ключей временно отключается, а после COMMIT включается обратно
    и проверяется через PRAGMA foreign_key_check.
    """
    db_path = Path(db_path)
    sql_path = Path(sql_path)

    if not sql_path.exists():
        raise FileNotFoundError(f"Исходный SQL-файл не найден: {sql_path}")

    if db_path.exists() and not reset:
        raise FileExistsError(
            f"База данных уже существует: {db_path}. "
            "Для пересоздания передайте флаг --reset."
        )

    db_path.parent.mkdir(parents=True, exist_ok=True)
    sql_script = sql_path.read_text(encoding="utf-8")

    # Сначала собираем и проверяем базу во временном файле, чтобы при сбое не повредить старую.
    tmp_db_path = db_path.with_name(f".{db_path.name}.tmp")
    if tmp_db_path.exists():
        tmp_db_path.unlink()

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(tmp_db_path), timeout=SQLITE_BUSY_TIMEOUT_MS / 1000.0)
        conn.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS};")
        # Временно отключаем FK на время начального импорта из-за порядка таблиц в shop.sql.
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.executescript(sql_script)

        # После полного выполнения скрипта и COMMIT включаем FK и проверяем целостность.
        conn.execute("PRAGMA foreign_keys = ON;")
        fk_enabled = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        if fk_enabled != 1:
            raise RuntimeError("Не удалось включить PRAGMA foreign_keys = ON после импорта.")

        integrity_rows = conn.execute("PRAGMA integrity_check;").fetchall()
        if integrity_rows != [("ok",)]:
            raise RuntimeError(f"Проверка целостности SQLite не пройдена: {integrity_rows}")

        fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_violations:
            raise RuntimeError(f"Найдены нарушения внешних ключей: {fk_violations}")

        counts: dict[str, int] = {}
        for table_name, expected_count in EXPECTED_TABLE_COUNTS.items():
            actual_count = conn.execute(f"SELECT COUNT(*) FROM {table_name};").fetchone()[0]
            counts[table_name] = int(actual_count)
            if actual_count != expected_count:
                raise RuntimeError(
                    f"Неожиданное количество записей в таблице {table_name}: "
                    f"получено {actual_count}, ожидалось {expected_count}."
                )

        conn.close()
        conn = None

        if db_path.exists() and reset:
            _cleanup_sqlite_sidecars(db_path)
        os.replace(tmp_db_path, db_path)
        return counts
    except Exception:
        if conn is not None:
            conn.close()
        if tmp_db_path.exists():
            tmp_db_path.unlink()
        raise


def main() -> int:
    """Точка входа CLI для создания или пересоздания базы магазина."""
    parser = argparse.ArgumentParser(description="Инициализация SQLite-базы магазина курсов.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Путь к файлу SQLite-базы.")
    parser.add_argument("--sql", type=Path, default=DEFAULT_SQL_PATH, help="Путь к SQL-скрипту.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Пересоздать базу данных, если файл уже существует.",
    )
    args = parser.parse_args()

    try:
        counts = init_database(db_path=args.db, sql_path=args.sql, reset=args.reset)
    except FileExistsError as exc:
        print(f"Отказ: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Ошибка инициализации базы: {exc}", file=sys.stderr)
        return 1

    print(f"База данных успешно создана: {args.db}")
    print("Проверка целостности (integrity_check) и внешних ключей (foreign_key_check): OK")
    for table_name, count in counts.items():
        print(f"  - {table_name}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
