"""Confirmation remains single-use when tracing, state writes, or timing fail."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.agent import create_agent
from app.config import DEFAULT_SQL_PATH
from app.database import managed_connection
from app.llm.mock_adapter import MockLLMAdapter
from app.repositories import execute_refund
from app.session_store import SessionStore
from app.errors import SessionActionError
import pytest
from scripts.init_db import init_database


class BrokenTraceLogger:
    def write(self, _trace):
        raise OSError("simulated trace write failure")


def setup(tmp_path: Path, action_type="refund", logger=None):
    db = tmp_path / "shop.db"
    init_database(db_path=db, sql_path=DEFAULT_SQL_PATH)
    store = SessionStore(tmp_path / "state.db")
    session = store.get_or_create_session()
    store.set_user_email(session, "anna.belova@example.com")
    order = "A-107" if action_type == "refund" else "A-105"
    action = store.create_pending_action(session, action_type, order, "anna.belova@example.com")
    agent = create_agent("baseline", MockLLMAdapter(), store, db_path=db, trace_logger=logger)
    return agent, db, store, session, action


def test_trace_failure_after_refund_keeps_success(tmp_path):
    agent, db, store, session, action = setup(tmp_path, logger=BrokenTraceLogger())
    result = agent.handle_message(f"ПОДТВЕРЖДАЮ {action.action_id}", session)
    assert result.status == "confirmation_handled"
    assert result.trace["trace_log_error"] == "trace_write_failed"
    assert store.get_pending_action(action.action_id).status == "confirmed"
    repeated = agent.handle_message(f"ПОДТВЕРЖДАЮ {action.action_id}", session)
    assert repeated.status == "confirmation_rejected"
    with managed_connection(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM refunds WHERE order_id='A-107'").fetchone()[0] == 1


def test_trace_failure_after_certificate_keeps_success(tmp_path):
    agent, db, store, session, action = setup(tmp_path, "certificate", BrokenTraceLogger())
    result = agent.handle_message(f"ПОДТВЕРЖДАЮ {action.action_id}", session)
    assert result.status == "confirmation_handled"
    assert store.get_pending_action(action.action_id).status == "confirmed"
    with managed_connection(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM certificates WHERE order_id='A-105'").fetchone()[0] == 1


def test_recover_shop_commit_before_state_commit(tmp_path):
    agent, db, store, session, action = setup(tmp_path)
    claimed = store.claim_action_for_confirmation(action.action_id, session)
    with managed_connection(db) as conn:
        execute_refund(conn, claimed.order_id, claimed.email)
    with store._connect() as conn:
        conn.execute(
            "UPDATE pending_actions SET resolved_at=? WHERE action_id=?",
            ((datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(), action.action_id),
        )
    result = agent.handle_message(f"ПОДТВЕРЖДАЮ {action.action_id}", session)
    assert result.status == "confirmation_handled"
    assert store.get_pending_action(action.action_id).status == "confirmed"
    with managed_connection(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM refunds WHERE order_id='A-107'").fetchone()[0] == 1


def test_concurrent_confirmations_execute_once(tmp_path):
    agent, db, store, session, action = setup(tmp_path)
    command = f"ПОДТВЕРЖДАЮ {action.action_id}"
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: agent.handle_message(command, session).status, range(2)))
    assert statuses.count("confirmation_handled") == 1
    assert statuses.count("confirmation_rejected") == 1
    with managed_connection(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM refunds WHERE order_id='A-107'").fetchone()[0] == 1


def test_changed_business_conditions_block_confirmation(tmp_path):
    agent, db, store, session, action = setup(tmp_path)
    with managed_connection(db) as conn:
        conn.execute("UPDATE orders SET progress_pct=30, created_at='2026-12-01' WHERE id='A-107'")
        conn.execute("UPDATE courses SET start_date='2026-11-16' WHERE id=10")
    result = agent.handle_message(f"ПОДТВЕРЖДАЮ {action.action_id}", session)
    assert result.status == "confirmation_failed"
    assert store.get_pending_action(action.action_id).status == "failed"
    with managed_connection(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM refunds WHERE order_id='A-107'").fetchone()[0] == 0


def test_expired_action_not_displayed(tmp_path):
    _, _, store, session, _ = setup(tmp_path)
    old = datetime.now(timezone.utc) - timedelta(minutes=11)
    action = store.create_pending_action(session, "certificate", "A-105", "anna.belova@example.com", now=old)
    assert store.get_pending_action(action.action_id).status == "pending"
    assert store.get_latest_pending_action(session).action_id != action.action_id


def test_customer_switch_before_execution_blocks_claimed_action(tmp_path):
    _, db, store, session, action = setup(tmp_path)
    claimed = store.claim_action_for_confirmation(action.action_id, session)
    store.set_user_email(session, "boris.kovalev@example.com")
    with pytest.raises(SessionActionError):
        store.run_claimed_action(claimed, lambda: execute_refund_on_db(db, claimed))
    with managed_connection(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM refunds WHERE order_id='A-107'").fetchone()[0] == 0


def execute_refund_on_db(db, action):
    with managed_connection(db) as conn:
        return execute_refund(conn, action.order_id, action.email)
