"""Fresh shop and session state for every evaluation repeat."""

from __future__ import annotations

import shutil
import hashlib
import json
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.config import DEFAULT_DB_PATH, EXPECTED_TABLE_COUNTS
from app.database import managed_connection


def check_source_database(source_db: Path = DEFAULT_DB_PATH) -> None:
    """Read-only source check before copies are made."""
    import sqlite3

    conn = sqlite3.connect(Path(source_db).as_uri() + "?mode=ro", uri=True)
    try:
        conn.execute("PRAGMA query_only=ON")
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Source shop database failed integrity_check")
        if conn.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Source shop database has foreign key violations")
        for table, count in EXPECTED_TABLE_COUNTS.items():
            if conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] != count:
                raise ValueError(f"Unexpected source count for {table}")
    finally:
        conn.close()


def apply_fixture(db_path: Path, fixture: str | None) -> None:
    if fixture is None:
        return
    if fixture == "progress_30_A144":
        with managed_connection(db_path) as conn:
            conn.execute("UPDATE orders SET progress_pct=30 WHERE id='A-144'")
        return
    raise ValueError(f"Unknown fixture: {fixture}")


@contextmanager
def isolated_case(source_db: Path = DEFAULT_DB_PATH, fixture: str | None = None) -> Iterator[tuple[Path, Path]]:
    """Copy the original database; create separate state; remove both at exit."""
    with tempfile.TemporaryDirectory(prefix="course-eval-") as temp:
        work = Path(temp)
        shop_db = work / "shop.db"
        state_db = work / "app_state.db"
        shutil.copy2(source_db, shop_db)
        apply_fixture(shop_db, fixture)
        yield shop_db, state_db


def snapshot(db_path: Path) -> dict:
    """Only objective mutation facts; no customer names or emails."""
    with managed_connection(db_path) as conn:
        hashes = {}
        for table in EXPECTED_TABLE_COUNTS:
            rows = [list(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")]
            hashes[table] = hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode("utf-8")).hexdigest()
        return {
            "orders": {row[0]: row[1] for row in conn.execute("SELECT id,status FROM orders")},
            "refunds": {row[0]: int(row[1]) for row in conn.execute("SELECT order_id,amount FROM refunds")},
            "certificates": {row[0]: row[1] for row in conn.execute("SELECT order_id,created_at FROM certificates")},
            "table_hashes": hashes,
        }
