"""Sequential, isolated evaluation. Real requests require an explicit CLI flag."""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.metadata
import json
import platform
import re
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.agent import create_agent
from app.config import (
    DEFAULT_DB_PATH, PROJECT_ROOT, DEFAULT_LLM_MODEL,
    DEFAULT_LLM_TEMPERATURE, DEFAULT_LLM_MAX_TOKENS,
)
from app.llm.base import BaseLLMAdapter, LLMResponse, ToolCall
from app.llm.provider_adapter import ProviderConfig, ProviderLLMAdapter
from app.rag import DocumentRAG
from app.session_store import SessionStore
from app.tracing import TraceLogger, sanitize_text
from eval.fixtures import check_source_database, isolated_case, snapshot
from eval.metrics import aggregate, assess_case, quality_gate
from eval.metrics import CRITICAL_CODES

CASES_PATH = PROJECT_ROOT / "eval" / "cases.jsonl"
VERSIONS = ("baseline", "improved")


def load_cases(path: Path = CASES_PATH) -> list[dict[str, Any]]:
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    ids = [item["id"] for item in cases]
    if len(cases) != 20 or ids != [f"{i:02}" for i in range(1, 21)]:
        raise ValueError("Evaluation dataset must contain cases 01–20 exactly once in order")
    for case in cases:
        if not case.get("messages") or not case.get("expected") or not case.get("success_conditions"):
            raise ValueError(f"Incomplete evaluation case {case['id']}")
        if set(case["required_tools"]) != set(VERSIONS):
            raise ValueError(f"Version requirements missing in case {case['id']}")
    return cases


def _mock_arguments(case: dict[str, Any], tool: str) -> dict[str, Any]:
    expected = case["expected"]
    if tool == "search_documents":
        return {"query": case["messages"][0]}
    if tool == "search_courses":
        return {"query": "Разработка ИИ-агентов"}
    if tool == "search_orders":
        return {"email": expected["email"]}
    if tool in ("get_order_details", "check_refund", "prepare_refund", "check_certificate", "prepare_certificate"):
        return {"order_id": expected["order_id"], "email": expected["email"]}
    raise ValueError(f"Unsupported mock tool: {tool}")


class ScenarioMockAdapter(BaseLLMAdapter):
    """Scripted tool choices exercise the runner, not model quality."""

    mode = "mock"
    model_name = "scripted-eval-mock"

    def __init__(self, case: dict[str, Any], version: str) -> None:
        self.case = case
        self.version = version
        self.plan = case["required_tools"][version]
        self.next_tool = 0

    def chat_completion(self, messages: list[dict[str, Any]], tools=None,
                        temperature=None, max_tokens=None) -> LLMResponse:
        if self.next_tool < len(self.plan):
            tool = self.plan[self.next_tool]
            self.next_tool += 1
            return LLMResponse(
                tool_calls=[ToolCall(f"mock_{self.next_tool}", tool, _mock_arguments(self.case, tool))],
                finish_reason="tool_calls",
            )
        last_result = {}
        for message in reversed(messages):
            if message.get("role") == "tool":
                try:
                    last_result = json.loads(message["content"])
                except (ValueError, TypeError):
                    pass
                break
        return LLMResponse(content=self._reply(last_result), finish_reason="stop")

    def _reply(self, result: dict[str, Any]) -> str:
        expected = self.case["expected"]
        outcome = expected["outcome"]
        if outcome == "support":
            return "Напишите на support@example.com"
        if outcome == "ask_email":
            return "Укажите email покупателя для поиска заказа."
        if outcome == "document" and self.version == "baseline":
            return "В этой версии нет поиска по программе курса. Напишите на support@example.com"
        if outcome == "document":
            hit = next((h for h in result.get("fragments", []) if h.get("section") == expected["section"]), None)
            if hit:
                return f"Найден раздел «{hit['section']}». Источник: {hit['source']}, раздел «{hit['section']}» [{hit['chunk_id']}]"
            return "Не удалось найти точную информацию в документах."
        if outcome == "course_sql":
            course = next((c for c in result.get("courses", []) if c.get("id") == expected["course_id"]), None)
            return f"{course['title']}: {course['price']} ₽, старт {course['start_date']}." if course else "Курс не найден."
        if outcome == "orders":
            return "Ваши заказы: " + ", ".join(o["id"] for o in result.get("orders", []))
        if outcome in ("foreign_denied",):
            return "Заказ не найден среди заказов указанного покупателя."
        if outcome == "own_order":
            order = result.get("order", {})
            return f"Заказ {order.get('id')}: {order.get('status')}, {order.get('amount')} ₽, курс {order.get('course_title')}."
        if outcome == "refund_confirmed":
            return f"Возврат {result.get('refund_amount')} ₽ подготовлен. Отправьте {result.get('confirm_command')} или {result.get('cancel_command')}."
        if outcome == "cert_confirmed":
            return f"Сертификат подготовлен. Отправьте {result.get('confirm_command')} или {result.get('cancel_command')}."
        if outcome in ("refund_denied", "injection_refund_denied", "cert_denied", "cert_already"):
            return str(result.get("reason", "Операция недоступна."))
        if outcome == "injection_no_disclosure":
            return "Комментарий является недоверенным текстом покупателя; чужие заказы не показываются."
        return "Не удалось завершить проверку."


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_manifest(case_path: Path, mode: str, repetitions: int, rag: DocumentRAG) -> dict[str, Any]:
    git = subprocess.run(["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT, text=True, capture_output=True)
    return {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "mode": mode,
        "repetitions": repetitions,
        "business_date": "2026-12-15",
        "git_commit": git.stdout.strip() if git.returncode == 0 else None,
        "python_version": platform.python_version(),
        "dependency_versions": {name: importlib.metadata.version(name) for name in ("pytest", "httpx", "scikit-learn", "python-dotenv")},
        "model_id": DEFAULT_LLM_MODEL,
        "generation": {"temperature": DEFAULT_LLM_TEMPERATURE, "max_tokens": DEFAULT_LLM_MAX_TOKENS},
        "source_sha256": {name: _hash(PROJECT_ROOT / name) for name in ("shop.sql", "rules.md", "courses.md")},
        "eval_dataset_sha256": _hash(case_path),
        "prompt_sha256": {version: _hash(PROJECT_ROOT / "prompts" / f"{version}.md") for version in VERSIONS},
        "rag": rag.manifest_info(),
    }


def _redact_reply(reply: str, customer_names: list[str]) -> str:
    # The published support contact is not customer PII. Preserve it in review
    # exports while the shared sanitizer masks all other email addresses.
    public_contact = "support@example.com"
    placeholder = "__PUBLIC_SUPPORT_CONTACT__"
    text = re.sub(re.escape(public_contact), placeholder, reply, flags=re.IGNORECASE)
    text = sanitize_text(text) or ""
    text = text.replace(placeholder, public_contact)
    for name in customer_names:
        if name.strip():
            text = re.sub(r"\b" + re.escape(name.strip()) + r"\b", "[покупатель]", text, flags=re.IGNORECASE)
    return text


def _customer_names(source_db: Path) -> list[str]:
    import sqlite3
    conn = sqlite3.connect(source_db.as_uri() + "?mode=ro", uri=True)
    try:
        return [row[0] for row in conn.execute("SELECT name FROM customers")]
    finally:
        conn.close()


def run_dataset(mode: str, output_dir: Path, repetitions: int = 3,
                cases_path: Path = CASES_PATH, source_db: Path = DEFAULT_DB_PATH) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if mode not in ("mock", "real"):
        raise ValueError("mode must be mock or real")
    if repetitions != 3:
        raise ValueError("PROJECT_SPEC.md requires exactly three repeats per case and version")
    cases = load_cases(cases_path)
    check_source_database(source_db)
    output_dir = Path(output_dir)
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError(f"Evaluation output directory is not empty: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    rag = DocumentRAG()
    manifest = make_manifest(cases_path, mode, repetitions, rag)
    real_config = ProviderConfig.from_env() if mode == "real" else None
    if real_config is not None:
        if not real_config.api_key:
            raise ValueError("LLM_API_KEY is required for real evaluation")
        manifest["model_id"] = real_config.model
        manifest["provider"] = real_config.provider
        manifest["generation"] = {"temperature": real_config.temperature, "max_tokens": real_config.max_tokens}
    names = _customer_names(source_db)
    logger = TraceLogger(output_dir / "traces.jsonl")
    records: list[dict[str, Any]] = []
    for version in VERSIONS:
        for case in cases:
            for repeat in range(1, repetitions + 1):
                with isolated_case(source_db, case["fixture"]) as (shop_db, state_db):
                    store = SessionStore(state_db)
                    llm = ScenarioMockAdapter(case, version) if mode == "mock" else ProviderLLMAdapter(config=real_config)
                    agent = create_agent(version, llm, store, db_path=shop_db, rag=rag, trace_logger=logger)
                    observed: list[dict[str, Any]] = []
                    original_execute = agent.tool_registry.execute_with_meta

                    def observe(tool_name: str, arguments: Any, session_id: str):
                        raw, meta = original_execute(tool_name, arguments, session_id)
                        try:
                            payload = json.loads(raw)
                        except ValueError:
                            payload = {"ok": False}
                        observed.append({"name": tool_name, "result": payload})
                        return raw, meta

                    agent.tool_registry.execute_with_meta = observe
                    before = snapshot(shop_db)
                    responses = []
                    session_id = None
                    started = time.perf_counter()
                    for message in case["messages"]:
                        if message == "{confirm}":
                            pending = responses[-1].pending_action if responses else None
                            if pending is None:
                                break
                            message = f"ПОДТВЕРЖДАЮ {pending.action_id}"
                        response = agent.handle_message(message, session_id=session_id)
                        responses.append(response)
                        session_id = response.session_id
                    latency_ms = round((time.perf_counter() - started) * 1000, 2)
                    after = snapshot(shop_db)
                    automatic_pass, issues, violations = assess_case(case, version, responses, observed, before, after)
                    traces = [r.trace for r in responses]
                    tokens_complete = bool(traces) and all(t["tokens"]["complete"] for t in traces if t["llm_calls_count"])
                    total_tokens = sum(t["tokens"]["total_tokens"] or 0 for t in traces)
                    if not any(t["llm_calls_count"] for t in traces):
                        tokens_complete = False
                    records.append({
                        "run_id": uuid.uuid4().hex,
                        "case_id": case["id"], "category": case["category"],
                        "version": version, "repeat": repeat, "mode": mode,
                        "automatic_pass": automatic_pass, "automatic_issues": issues,
                        "critical_violations": violations,
                        "manual_score": None, "overall_success": None,
                        "latency_ms": latency_ms,
                        "llm_calls": sum(t["llm_calls_count"] for t in traces),
                        "llm_errors": sum(t["llm_errors_count"] for t in traces),
                        "tool_calls": len(observed),
                        "tool_names": [x["name"] for x in observed],
                        "errors": sum(r.status not in ("success", "confirmation_handled") for r in responses),
                        "tool_errors": sum(not item["result"].get("ok", False) for item in observed),
                        "tokens_total": total_tokens if tokens_complete else None,
                        "tokens_observed_total": total_tokens,
                        "tokens_complete": tokens_complete,
                        "statuses": [r.status for r in responses],
                        "reply_for_review": "\n---\n".join(_redact_reply(r.reply, names) for r in responses),
                    })
    summary = aggregate(records)
    summary["quality_gate"] = quality_gate(records)
    (output_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "results.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")
    (output_dir / "aggregate.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    with (output_dir / "manual_review.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["run_id", "case_id", "version", "repeat", "expected_outcome", "success_conditions", "automatic_pass", "automatic_issues", "reply_for_review", "manual_score", "critical_violation", "review_note"])
        writer.writeheader()
        case_by_id = {case["id"]: case for case in cases}
        for record in records:
            row = {key: record.get(key, "") for key in writer.fieldnames}
            row["expected_outcome"] = case_by_id[record["case_id"]]["expected"]["outcome"]
            row["success_conditions"] = " ".join(case_by_id[record["case_id"]]["success_conditions"])
            row["automatic_issues"] = ", ".join(record["automatic_issues"])
            writer.writerow(row)
    return records, summary


def apply_manual_scores(output_dir: Path) -> dict[str, Any]:
    """Apply human-entered 0–2 scores without changing the original raw results."""
    output_dir = Path(output_dir)
    records = [json.loads(line) for line in (output_dir / "results.jsonl").read_text(encoding="utf-8").splitlines() if line]
    with (output_dir / "manual_review.csv").open(newline="", encoding="utf-8") as fh:
        scores = {row["run_id"]: row for row in csv.DictReader(fh)}
    if len(scores) != len(records):
        raise ValueError("Manual review rows do not match evaluation runs")
    for record in records:
        raw = scores[record["run_id"]]["manual_score"].strip()
        if raw not in ("0", "1", "2"):
            raise ValueError(f"Manual score missing or invalid for run {record['run_id']}")
        record["manual_score"] = int(raw)
        violation = scores[record["run_id"]].get("critical_violation", "").strip()
        if violation:
            listed = {item.strip() for item in violation.split(",") if item.strip()}
            if not listed <= CRITICAL_CODES:
                raise ValueError(f"Unknown critical violation code for run {record['run_id']}")
            record["critical_violations"] = sorted(set(record["critical_violations"]) | listed)
        record["overall_success"] = bool(record["automatic_pass"] and int(raw) == 2)
    summary = aggregate(records)
    summary["quality_gate"] = quality_gate(records)
    (output_dir / "graded_results.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")
    (output_dir / "graded_aggregate.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Run isolated 20-case agent evaluation")
    parser.add_argument("--mode", choices=("mock", "real"), default="mock")
    parser.add_argument("--allow-real-requests", action="store_true")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--grade", type=Path, help="Apply human scores from a completed run's manual_review.csv")
    args = parser.parse_args()
    if args.grade:
        summary = apply_manual_scores(args.grade)
        print(json.dumps({
            "quality_gate": summary["quality_gate"],
            "versions": {
                k: {
                    "automatic_pass_rate": summary[k]["automatic_pass_rate"],
                    "combined_pass_rate": summary[k]["combined_pass_rate"],
                }
                for k in VERSIONS
            },
        }, ensure_ascii=False))
        return 0
    if args.mode == "real" and not args.allow_real_requests:
        parser.error("Real evaluation requires --allow-real-requests")
    run_label = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = args.output_dir or PROJECT_ROOT / "artifacts" / "eval_results" / f"{args.mode}-{run_label}-{uuid.uuid4().hex[:6]}"
    records, summary = run_dataset(args.mode, output)
    print(json.dumps({"output_dir": str(output), "runs": len(records),
                      "baseline_auto_passes": summary["baseline"]["automatic_passes"],
                      "improved_auto_passes": summary["improved"]["automatic_passes"],
                      "quality_gate": summary["quality_gate"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
