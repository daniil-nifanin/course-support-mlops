"""Bounded, read-only monitoring report from structured traces and reviewed feedback."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter, deque
from pathlib import Path

from app.config import DEFAULT_TRACE_LOG_PATH
from app.feedback import DEFAULT_FEEDBACK_DB, FeedbackStore

TECHNICAL_ERRORS = {
    "llm_error", "tool_timeout", "token_limit", "limit_reached", "internal_error",
    "unhealthy", "confirmation_failed",
}
HANDLED_STATUSES = {
    "success", "confirmation_handled", "confirmation_rejected", "validation_error",
    "access_denied", "unknown_session", "feedback_received", "feedback_not_found",
    "feedback_duplicate",
}


def report(trace_path: Path = DEFAULT_TRACE_LOG_PATH, *, mode: str = "real",
           feedback_db: Path = DEFAULT_FEEDBACK_DB,
           graded_aggregate: Path | None = None) -> dict:
    """Report technical health; answer quality is reported only from separate evidence."""
    if mode not in ("real", "mock", "all"):
        raise ValueError("mode must be real, mock or all")
    path = Path(trace_path)
    if not path.is_file():
        raise FileNotFoundError(path)
    count = errors = latency = tools = llm_errors = observed_tokens = complete_tokens = 0
    token_covered = 0
    statuses: Counter[str] = Counter()
    window: deque[bool] = deque(maxlen=20)
    invalid_lines = 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                invalid_lines += 1
                continue
            if not isinstance(row, dict) or row.get("llm_mode") not in ("real", "mock"):
                invalid_lines += 1
                continue
            if mode != "all" and row["llm_mode"] != mode:
                continue
            status = row.get("status")
            if (not isinstance(status, str) or not isinstance(row.get("latency_ms"), (int, float))
                or not math.isfinite(row["latency_ms"])):
                invalid_lines += 1
                continue
            try:
                tool_count = max(0, int(row.get("tool_calls_count") or 0))
                llm_error_count = max(0, int(row.get("llm_errors_count") or 0))
            except (TypeError, ValueError):
                invalid_lines += 1
                continue
            failed = status in TECHNICAL_ERRORS or status not in HANDLED_STATUSES
            count += 1
            errors += failed
            window.append(failed)
            statuses[status] += 1
            latency += max(0, row["latency_ms"])
            tools += tool_count
            llm_errors += llm_error_count
            token = row.get("tokens") or {}
            if isinstance(token, dict) and isinstance(token.get("total_tokens"), int):
                observed_tokens += max(0, token["total_tokens"])
                if token.get("complete") is True:
                    complete_tokens += max(0, token["total_tokens"])
                    token_covered += 1
    feedback = FeedbackStore(feedback_db).rows(mode) if Path(feedback_db).is_file() else []
    reviewed = [row for row in feedback if row["reviewed_at"] is not None]
    incidents = [row for row in reviewed if row["critical_code"]]
    quality = {
        "feedback_count": len(feedback), "pending_review": len(feedback) - len(reviewed),
        "reviewed_count": len(reviewed),
        "reviewed_score_2_rate": (sum(row["reviewer_score"] == 2 for row in reviewed) / len(reviewed)
                                  if reviewed else None),
        "critical_incidents_reviewed": len(incidents),
    }
    if graded_aggregate is not None:
        graded = json.loads(Path(graded_aggregate).read_text(encoding="utf-8"))
        quality["evaluation"] = {
            "source": str(Path(graded_aggregate).name), "quality_gate": graded["quality_gate"],
            "baseline_combined_pass_rate": graded["baseline"]["combined_pass_rate"],
            "improved_combined_pass_rate": graded["improved"]["combined_pass_rate"],
            "critical_violations": sum(graded[v]["security_violations"] for v in ("baseline", "improved")),
        }
    last20_error_rate = sum(window) / 20 if len(window) == 20 else None
    signals = []
    if last20_error_rate is not None:
        if 1 - last20_error_rate < 0.8:
            signals.append("technical_success_below_80pct_last20")
        if last20_error_rate > 0.1:
            signals.append("technical_errors_above_10pct_last20")
    critical_count = len(incidents) + quality.get("evaluation", {}).get("critical_violations", 0)
    if critical_count:
        signals.append("critical_security_incident_investigate_immediately")
    return {
        "mode": mode, "trace_count": count, "invalid_trace_lines": invalid_lines,
        "technical_success_rate": (count - errors) / count if count else None,
        "technical_error_rate": errors / count if count else None,
        "technical_errors": errors, "mean_latency_ms": round(latency / count, 2) if count else None,
        "tool_calls": tools, "llm_errors": llm_errors, "statuses": dict(statuses),
        "critical_violations_detected": critical_count,
        "tokens_observed_total": observed_tokens, "tokens_complete_total": complete_tokens,
        "token_complete_requests": token_covered, "last20_error_rate": last20_error_rate,
        "answer_quality": quality, "signals": signals,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Read-only technical monitoring report")
    parser.add_argument("--trace-path", type=Path, default=DEFAULT_TRACE_LOG_PATH)
    parser.add_argument("--feedback-db", type=Path, default=DEFAULT_FEEDBACK_DB)
    parser.add_argument("--graded-aggregate", type=Path)
    parser.add_argument("--mode", choices=("real", "mock", "all"), default="real")
    args = parser.parse_args()
    print(json.dumps(report(args.trace_path, mode=args.mode, feedback_db=args.feedback_db,
                            graded_aggregate=args.graded_aggregate), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
