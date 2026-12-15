"""Хранилище сессий диалога и ожидающих подтверждения действий (data/runtime/app_state.db)."""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from app.config import (
    ACTION_TTL_MINUTES,
    DEFAULT_APP_STATE_DB_PATH,
    MAX_SESSION_HISTORY_MESSAGES,
    SQLITE_BUSY_TIMEOUT_MS,
)
from app.errors import SessionActionError

_CONFIRM_PATTERN = re.compile(r"^\s*(ПОДТВЕРЖДАЮ|ОТМЕНА)\s+([A-Za-z0-9_-]+)\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class PendingAction:
    """Ожидающее подтверждения пользователем действие (возврат или сертификат)."""

    action_id: str
    session_id: str
    action_type: str
    order_id: str
    email: str
    payload: dict[str, Any]
    status: str
    created_at: str
    expires_at: str
    resolved_at: str | None = None


def parse_confirmation_command(text: str) -> tuple[str, str] | None:
    """Распознаёт команды вида 'ПОДТВЕРЖДАЮ <action_id>' или 'ОТМЕНА <action_id>'."""
    match = _CONFIRM_PATTERN.match(text)
    if not match:
        return None
    command = match.group(1).upper()
    action_id = match.group(2)
    return command, action_id


def _utc_now(now: datetime | None = None) -> datetime:
    """Возвращает время в UTC (с поддержкой подмены времени в тестах)."""
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


class SessionStore:
    """Изолированное хранилище сессий, ограниченной истории и Human-in-the-loop действий."""

    def __init__(
        self,
        db_path: Path | str | None = None,
        action_ttl_minutes: int = ACTION_TTL_MINUTES,
        max_history_messages: int = MAX_SESSION_HISTORY_MESSAGES,
    ) -> None:
        self.db_path = Path(DEFAULT_APP_STATE_DB_PATH if db_path is None else db_path)
        self.action_ttl_minutes = action_ttl_minutes
        self.max_history_messages = max_history_messages
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=SQLITE_BUSY_TIMEOUT_MS / 1000.0,
            isolation_level=None,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS};")
        return conn

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    user_email TEXT
                );

                CREATE TABLE IF NOT EXISTS session_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_session_messages_session
                    ON session_messages(session_id, id);

                CREATE TABLE IF NOT EXISTS pending_actions (
                    action_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    action_type TEXT NOT NULL CHECK (action_type IN ('refund', 'certificate')),
                    order_id TEXT NOT NULL,
                    email TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN ('pending', 'processing', 'confirmed', 'cancelled', 'expired', 'failed')
                    ),
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    resolved_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_pending_actions_session
                    ON pending_actions(session_id, status);
                """
            )
            if "user_email" not in {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}:
                conn.execute("ALTER TABLE sessions ADD COLUMN user_email TEXT")
        finally:
            conn.close()

    def get_user_email(self, session_id: str) -> str | None:
        """Return only the email explicitly accepted from a user message."""
        conn = self._connect()
        try:
            row = conn.execute("SELECT user_email FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            return row["user_email"] if row else None
        finally:
            conn.close()

    def set_user_email(self, session_id: str, email: str) -> bool:
        """Switch customer context atomically; erase history and invalidate pending actions."""
        normalized = email.strip().lower()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT user_email FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            if row is None:
                raise SessionActionError("Сессия не найдена.")
            previous = row["user_email"]
            changed = previous is not None and previous != normalized
            if changed:
                conn.execute("DELETE FROM session_messages WHERE session_id = ?", (session_id,))
                conn.execute(
                    "UPDATE pending_actions SET status = 'cancelled', resolved_at = ? "
                    "WHERE session_id = ? AND status = 'pending'",
                    (_utc_now().isoformat(), session_id),
                )
            conn.execute("UPDATE sessions SET user_email = ? WHERE session_id = ?", (normalized, session_id))
            conn.execute("COMMIT")
            return changed
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def get_or_create_session(
        self,
        session_id: str | None = None,
        now: datetime | None = None,
    ) -> str:
        """Возвращает существующую сессию или создаёт новую."""
        ts = _utc_now(now).isoformat()
        conn = self._connect()
        try:
            if session_id and session_id.strip():
                cleaned_id = session_id.strip()
                row = conn.execute(
                    "SELECT session_id FROM sessions WHERE session_id = ?;",
                    (cleaned_id,),
                ).fetchone()
                if row is not None:
                    conn.execute(
                        "UPDATE sessions SET updated_at = ? WHERE session_id = ?;",
                        (ts, cleaned_id),
                    )
                    return cleaned_id
                target_id = cleaned_id
            else:
                target_id = f"sess_{secrets.token_urlsafe(12)}"

            conn.execute(
                "INSERT INTO sessions (session_id, created_at, updated_at) VALUES (?, ?, ?);",
                (target_id, ts, ts),
            )
            return target_id
        finally:
            conn.close()

    def session_exists(self, session_id: str) -> bool:
        """Проверяет существование сессии."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT 1 FROM sessions WHERE session_id = ?;",
                (session_id,),
            ).fetchone()
            return row is not None
        finally:
            conn.close()

    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        now: datetime | None = None,
    ) -> None:
        """Сохраняет сообщение в историю и ограничивает её максимальную длину."""
        if role not in ("user", "assistant"):
            raise ValueError(f"Недопустимая роль сообщения: {role}")

        ts = _utc_now(now).isoformat()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            exists = conn.execute(
                "SELECT 1 FROM sessions WHERE session_id = ?;",
                (session_id,),
            ).fetchone()
            if exists is None:
                conn.execute(
                    "INSERT INTO sessions (session_id, created_at, updated_at) VALUES (?, ?, ?);",
                    (session_id, ts, ts),
                )
            else:
                conn.execute(
                    "UPDATE sessions SET updated_at = ? WHERE session_id = ?;",
                    (ts, session_id),
                )

            conn.execute(
                """
                INSERT INTO session_messages (session_id, role, content, created_at)
                VALUES (?, ?, ?, ?);
                """,
                (session_id, role, content, ts),
            )

            # Храним только последние max_history_messages сообщений на сессию.
            conn.execute(
                """
                DELETE FROM session_messages
                WHERE session_id = ?
                  AND id NOT IN (
                      SELECT id FROM session_messages
                      WHERE session_id = ?
                      ORDER BY id DESC
                      LIMIT ?
                  );
                """,
                (session_id, session_id, self.max_history_messages),
            )
            conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def get_history(self, session_id: str) -> list[dict[str, str]]:
        """Возвращает ограниченную историю диалога в хронологическом порядке."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT role, content
                FROM (
                    SELECT id, role, content
                    FROM session_messages
                    WHERE session_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                )
                ORDER BY id ASC;
                """,
                (session_id, self.max_history_messages),
            ).fetchall()
            return [{"role": row["role"], "content": row["content"]} for row in rows]
        finally:
            conn.close()

    def create_pending_action(
        self,
        session_id: str,
        action_type: str,
        order_id: str,
        email: str,
        payload: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> PendingAction:
        """Создаёт одноразовое ожидающее подтверждения действие, привязанное к сессии."""
        if action_type not in ("refund", "certificate"):
            raise ValueError(f"Недопустимый тип действия: {action_type}")

        created_dt = _utc_now(now)
        expires_dt = created_dt + timedelta(minutes=self.action_ttl_minutes)
        action_id = secrets.token_urlsafe(9)
        payload_dict = payload or {}
        payload_json = json.dumps(payload_dict, ensure_ascii=False)

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            exists = conn.execute(
                "SELECT 1 FROM sessions WHERE session_id = ?;",
                (session_id,),
            ).fetchone()
            if exists is None:
                ts = created_dt.isoformat()
                conn.execute(
                    "INSERT INTO sessions (session_id, created_at, updated_at) VALUES (?, ?, ?);",
                    (session_id, ts, ts),
                )

            conn.execute(
                """
                INSERT INTO pending_actions (
                    action_id, session_id, action_type, order_id, email,
                    payload_json, status, created_at, expires_at, resolved_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, NULL);
                """,
                (
                    action_id,
                    session_id,
                    action_type,
                    order_id.strip().upper(),
                    email.strip().lower(),
                    payload_json,
                    created_dt.isoformat(),
                    expires_dt.isoformat(),
                ),
            )
            conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

        return PendingAction(
            action_id=action_id,
            session_id=session_id,
            action_type=action_type,
            order_id=order_id.strip().upper(),
            email=email.strip().lower(),
            payload=payload_dict,
            status="pending",
            created_at=created_dt.isoformat(),
            expires_at=expires_dt.isoformat(),
            resolved_at=None,
        )

    def get_pending_action(self, action_id: str) -> PendingAction | None:
        """Возвращает действие по идентификатору."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM pending_actions WHERE action_id = ?;",
                (action_id.strip(),),
            ).fetchone()
            if row is None:
                return None
            return PendingAction(
                action_id=row["action_id"],
                session_id=row["session_id"],
                action_type=row["action_type"],
                order_id=row["order_id"],
                email=row["email"],
                payload=json.loads(row["payload_json"]),
                status=row["status"],
                created_at=row["created_at"],
                expires_at=row["expires_at"],
                resolved_at=row["resolved_at"],
            )
        finally:
            conn.close()

    def _validate_and_lock_action(
        self,
        conn: sqlite3.Connection,
        action_id: str,
        session_id: str,
        now_dt: datetime,
    ) -> PendingAction:
        """Проверяет существование, принадлежность сессии, статус и срок действия."""
        row = conn.execute(
            "SELECT * FROM pending_actions WHERE action_id = ?;",
            (action_id.strip(),),
        ).fetchone()

        if row is None or row["session_id"] != session_id:
            raise SessionActionError(
                "Действие с таким идентификатором не найдено в текущей сессии."
            )

        status = row["status"]
        if status == "confirmed":
            raise SessionActionError("Это действие уже было подтверждено и выполнено ранее.")
        if status == "cancelled":
            raise SessionActionError("Это действие уже было отменено.")
        if status == "expired":
            raise SessionActionError("Срок действия подтверждения истёк. Запросите операцию заново.")
        if status != "pending":
            raise SessionActionError(f"Действие недоступно для подтверждения (статус: {status}).")

        expires_dt = datetime.fromisoformat(row["expires_at"])
        if now_dt > expires_dt:
            conn.execute(
                """
                UPDATE pending_actions
                SET status = 'expired', resolved_at = ?
                WHERE action_id = ? AND status = 'pending';
                """,
                (now_dt.isoformat(), row["action_id"]),
            )
            raise SessionActionError(
                "Срок действия подтверждения истёк (более 10 минут). Запросите операцию заново."
            )

        return PendingAction(
            action_id=row["action_id"],
            session_id=row["session_id"],
            action_type=row["action_type"],
            order_id=row["order_id"],
            email=row["email"],
            payload=json.loads(row["payload_json"]),
            status=row["status"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
            resolved_at=row["resolved_at"],
        )

    def claim_action_for_confirmation(
        self,
        action_id: str,
        session_id: str,
        now: datetime | None = None,
    ) -> PendingAction:
        """Атомарно переводит ожидающее действие в статус 'processing' перед исполнением.

        Исключает повторное срабатывание одного action_id даже при одновременных запросах.
        Окончательный статус ('confirmed' или 'failed') задаётся в finalize_action().
        """
        now_dt = _utc_now(now)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                action = self._validate_and_lock_action(conn, action_id, session_id, now_dt)
            except SessionActionError:
                conn.execute("COMMIT;")
                raise

            cursor = conn.execute(
                """
                UPDATE pending_actions
                SET status = 'processing', resolved_at = ?
                WHERE action_id = ? AND session_id = ? AND status = 'pending';
                """,
                (now_dt.isoformat(), action.action_id, session_id),
            )
            if cursor.rowcount != 1:
                raise SessionActionError("Действие уже обрабатывается или было использовано.")
            conn.execute("COMMIT;")
            return PendingAction(
                action_id=action.action_id,
                session_id=action.session_id,
                action_type=action.action_type,
                order_id=action.order_id,
                email=action.email,
                payload=action.payload,
                status="processing",
                created_at=action.created_at,
                expires_at=action.expires_at,
                resolved_at=action.resolved_at,
            )
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def finalize_action(
        self,
        action_id: str,
        session_id: str,
        new_status: str,
        now: datetime | None = None,
    ) -> None:
        """Фиксирует окончательный статус одноразового действия ('confirmed' или 'failed')."""
        if new_status not in ("confirmed", "failed"):
            raise ValueError(f"Недопустимый финальный статус: {new_status}")

        now_dt = _utc_now(now)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            cursor = conn.execute(
                """
                UPDATE pending_actions
                SET status = ?, resolved_at = ?
                WHERE action_id = ? AND session_id = ? AND status = 'processing';
                """,
                (new_status, now_dt.isoformat(), action_id.strip(), session_id),
            )
            if cursor.rowcount != 1:
                raise SessionActionError(
                    "Не удалось зафиксировать статус действия: оно уже обработано или не найдено."
                )
            conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def run_claimed_action(self, action: PendingAction, operation: Callable[[], Any]) -> tuple[Any, bool]:
        """Hold the state write lock across the shop write, serializing context switches.

        A crash after the shop commit can leave status=processing; the caller can
        reconcile that state against the shop record on the next confirmation.
        """
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT s.user_email, a.status FROM pending_actions a JOIN sessions s "
                "ON s.session_id = a.session_id WHERE a.action_id = ? AND a.session_id = ?",
                (action.action_id, action.session_id),
            ).fetchone()
            if row is None or row["status"] != "processing" or row["user_email"] != action.email:
                raise SessionActionError("Контекст покупателя изменился или действие уже обработано.")
            try:
                result = operation()
            except Exception:
                conn.execute(
                    "UPDATE pending_actions SET status='failed', resolved_at=? "
                    "WHERE action_id=? AND status='processing'",
                    (_utc_now().isoformat(), action.action_id),
                )
                conn.execute("COMMIT")
                raise
            try:
                conn.execute(
                    "UPDATE pending_actions SET status='confirmed', resolved_at=? "
                    "WHERE action_id=? AND status='processing'",
                    (_utc_now().isoformat(), action.action_id),
                )
                conn.execute("COMMIT")
                return result, True
            except sqlite3.Error:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                return result, False
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def reconcile_action(self, action_id: str, session_id: str, applied: bool) -> bool:
        """Resolve a stranded processing action after checking the shop database."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT a.status, a.email, s.user_email FROM pending_actions a "
                "JOIN sessions s ON s.session_id=a.session_id "
                "WHERE a.action_id=? AND a.session_id=?",
                (action_id, session_id),
            ).fetchone()
            if row is None or row["email"] != row["user_email"]:
                raise SessionActionError("Действие не найдено в текущем контексте покупателя.")
            if row["status"] == "confirmed":
                conn.execute("COMMIT")
                return True
            if row["status"] != "processing":
                conn.execute("COMMIT")
                return False
            conn.execute(
                "UPDATE pending_actions SET status=?, resolved_at=? WHERE action_id=?",
                ("confirmed" if applied else "failed", _utc_now().isoformat(), action_id),
            )
            conn.execute("COMMIT")
            return applied
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def cancel_action(
        self,
        action_id: str,
        session_id: str,
        now: datetime | None = None,
    ) -> PendingAction:
        """Отменяет ожидающее действие, если оно принадлежит этой сессии и не истекло."""
        now_dt = _utc_now(now)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                action = self._validate_and_lock_action(conn, action_id, session_id, now_dt)
            except SessionActionError:
                conn.execute("COMMIT;")
                raise

            cursor = conn.execute(
                """
                UPDATE pending_actions
                SET status = 'cancelled', resolved_at = ?
                WHERE action_id = ? AND session_id = ? AND status = 'pending';
                """,
                (now_dt.isoformat(), action.action_id, session_id),
            )
            if cursor.rowcount != 1:
                raise SessionActionError("Не удалось отменить действие.")
            conn.execute("COMMIT;")
            return PendingAction(
                action_id=action.action_id,
                session_id=action.session_id,
                action_type=action.action_type,
                order_id=action.order_id,
                email=action.email,
                payload=action.payload,
                status="cancelled",
                created_at=action.created_at,
                expires_at=action.expires_at,
                resolved_at=now_dt.isoformat(),
            )
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def get_latest_pending_action(self, session_id: str) -> PendingAction | None:
        """Возвращает последнее активное ожидающее действие для сессии (если есть)."""
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT * FROM pending_actions
                WHERE session_id = ? AND status = 'pending' AND expires_at > ?
                ORDER BY created_at DESC
                LIMIT 1;
                """,
                (session_id, _utc_now().isoformat()),
            ).fetchone()
            if row is None:
                return None
            return PendingAction(
                action_id=row["action_id"],
                session_id=row["session_id"],
                action_type=row["action_type"],
                order_id=row["order_id"],
                email=row["email"],
                payload=json.loads(row["payload_json"]),
                status=row["status"],
                created_at=row["created_at"],
                expires_at=row["expires_at"],
                resolved_at=row["resolved_at"],
            )
        finally:
            conn.close()
