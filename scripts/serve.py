"""Initialize an isolated runtime shop database, then launch the API."""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn

from app.config import DATA_DIR, DEFAULT_SQL_PATH
from scripts.init_db import init_database


def main() -> None:
    db_path = Path(os.getenv("SHOP_DB_PATH", DATA_DIR / "runtime" / "shop.db"))
    if not db_path.exists():
        init_database(db_path=db_path, sql_path=DEFAULT_SQL_PATH)
    uvicorn.run("app.api:app", host=os.getenv("API_HOST", "127.0.0.1"),
                port=int(os.getenv("API_PORT", "8000")), workers=1)


if __name__ == "__main__":
    main()
