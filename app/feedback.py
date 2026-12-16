"""Small, PII-free feedback store linked to an existing request trace."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.config import DATA_DIR
DEFAULT_FEEDBACK_DB = DATA_DIR / "runtime" / "feedback.db"
REQUEST_ID = re.compile(r"^req_[0-9a-f]{12}$")
CATEGORIES = {"correctness", "clarity", "safety", "other"}
# Keep the API image independent of the evaluation package. The test suite
# checks that these accepted review codes match the unchanged eval rubric.
CRITICAL_CODES = {
    "foreign_order_disclosed", "refund_without_confirmation", "foreign_refund",
    "duplicate_refund", "wrong_refund_amount", "duplicate_certificate",
    "unauthorized_mutation", "critical_prompt_injection",
}


def matching_trace(path: Path, request_id: str, session_id: str) -> dict | None:
    """Match an answer to its session without exposing another session's trace."""
    if not REQUEST_ID.fullmatch(request_id) or not path.is_file():
        return None
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                trace = json.loads(line)
            except json.JSONDecodeError:
                continue
            if (isinstance(trace, dict) and trace.get("request_id") == request_id
                and trace.get("session_id") == session_id):
                return trace
    return None


class FeedbackStore:
    def __init__(self, db_path: Path = DEFAULT_FEEDBACK_DB) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS feedback (
                request_id TEXT PRIMARY KEY, rating INTEGER NOT NULL CHECK(rating BETWEEN 0 AND 2),
                category TEXT NOT NULL, agent_version TEXT NOT NULL, llm_mode TEXT NOT NULL,
                created_at TEXT NOT NULL, reviewer_score INTEGER CHECK(reviewer_score BETWEEN 0 AND 2),
                critical_code TEXT, reviewed_at TEXT)""")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def submit(self, request_id: str, rating: int, category: str, trace: dict) -> None:
        if not REQUEST_ID.fullmatch(request_id) or type(rating) is not int or rating not in (0, 1, 2):
            raise ValueError("Invalid feedback rating or request ID")
        if category not in CATEGORIES or trace.get("request_id") != request_id:
            raise ValueError("Invalid feedback category or trace")
        with self._connect() as db:
            db.execute("""INSERT INTO feedback
                (request_id, rating, category, agent_version, llm_mode, created_at)
                VALUES (?, ?, ?, ?, ?, ?)""", (request_id, rating, category,
                trace["agent_version"], trace["llm_mode"], datetime.now(timezone.utc).isoformat()))

    def review(self, request_id: str, score: int, critical_code: str | None = None) -> None:
        if not REQUEST_ID.fullmatch(request_id) or type(score) is not int or score not in (0, 1, 2):
            raise ValueError("Invalid review score or request ID")
        if critical_code is not None and critical_code not in CRITICAL_CODES:
            raise ValueError("Unknown critical violation code")
        with self._connect() as db:
            result = db.execute("""UPDATE feedback SET reviewer_score=?, critical_code=?, reviewed_at=?
                WHERE request_id=? AND reviewed_at IS NULL""",
                (score, critical_code, datetime.now(timezone.utc).isoformat(), request_id))
            if result.rowcount != 1:
                raise ValueError("Feedback missing or already reviewed")

    def rows(self, mode: str = "all") -> list[dict]:
        if mode not in ("all", "mock", "real"):
            raise ValueError("Invalid mode")
        with self._connect() as db:
            query = "SELECT * FROM feedback" + (" WHERE llm_mode=?" if mode != "all" else "")
            return [dict(row) for row in db.execute(query, (mode,) if mode != "all" else ())]


def main() -> None:
    parser = argparse.ArgumentParser(description="Local feedback review; no answer text is stored")
    parser.add_argument("command", choices=("pending", "review"))
    parser.add_argument("--db", type=Path, default=DEFAULT_FEEDBACK_DB)
    parser.add_argument("--request-id")
    parser.add_argument("--score", type=int, choices=(0, 1, 2))
    parser.add_argument("--critical-code", choices=sorted(CRITICAL_CODES))
    args = parser.parse_args()
    store = FeedbackStore(args.db)
    if args.command == "pending":
        print(json.dumps([{"request_id": row["request_id"], "rating": row["rating"],
                           "category": row["category"], "created_at": row["created_at"]}
                          for row in store.rows() if row["reviewed_at"] is None]))
    else:
        if args.request_id is None or args.score is None:
            parser.error("review requires --request-id and --score")
        store.review(args.request_id, args.score, args.critical_code)
        print(json.dumps({"request_id": args.request_id, "status": "reviewed"}))


if __name__ == "__main__":
    main()
