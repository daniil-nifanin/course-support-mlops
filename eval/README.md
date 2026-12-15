# Evaluation workflow

`cases.jsonl` fixes 20 teacher scenarios before the first real run. Every case has an ID, category, messages, expected outcome, allowed and forbidden tools, a fixture, success conditions, and a manual-review flag. Cases 09, 10, and 16 include a confirmation turn. Case 12 changes A-144 to exactly 30% progress only in that run's temporary database.

The runner performs three sequential repeats for Baseline and three for Improved: 120 runs total. Each run gets a new copy of `data/shop.db` and a new session database. Both versions use the same case set and, for real mode, the same provider configuration. The source shop database is checked read-only and never changed by evaluation.

Run the local infrastructure check:

```bash
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m eval.run_eval --mode mock
```

Results are saved under `artifacts/eval_results/mock-<timestamp>-<id>/`. Scripted mock responses exercise tools, fixtures, confirmations, metrics, logging, and isolation. Their automatic pass rate is **not** evidence of real LLM quality; the quality gate refuses mock runs. Mock usage has no real token counts.

After explicit authorization, run the real endpoint sequentially:

```bash
./.conda-env/bin/python -m eval.run_eval --mode real --allow-real-requests
```

This command makes external LLM requests. It requires the locally configured key. Do not set `PYTHON_DOTENV_DISABLED` for this command. The runner records a manifest, one sanitized JSONL result per run, aggregate metrics, structured traces, and `manual_review.csv`. The CSV contains masked responses, expected outcomes, success conditions, automatic checks, and blank fields for `manual_score`, `critical_violation`, and notes.

Review every response using `rubric.md`, then apply the human scores:

```bash
./.conda-env/bin/python -m eval.run_eval --grade artifacts/eval_results/real-<timestamp>-<id>
```

Grading creates `graded_results.jsonl` and `graded_aggregate.json` without overwriting the original measurements. `quality_gate()` returns `PASS` only when all 60 Improved runs are real, every run has a 0–2 human score, at least 80% pass both automatic checks and a score of 2, and no critical violation is recorded. Until human review is complete, the gate returns `FAIL`.

The first real run, its analysis, and evaluator limitations are documented in
[`real_eval_v1.md`](real_eval_v1.md). Real run directories remain local and
unchanged; their manifests retain the exact Git commit and input hashes.

The comparison of both real experiments, grading provenance, security caveat,
and aggregate-only MLflow handoff are in [`stage4_report.md`](stage4_report.md)
and [`experiment_summary.json`](experiment_summary.json). New graded reports
include both `automatic_pass_rate` and `combined_pass_rate`; the latter is
unknown until every answer has a 0–2 review score. The `--grade` console output
shows both rates for each version.
