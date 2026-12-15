# Project status — 2026-12-15

Source of truth: `PROJECT_SPEC.md`. Deadline: 2026-12-20. Current authorized scope: fixes and stage 4 through mock evaluation. Real evaluation and external LLM requests are deferred until user approval. No remote Git repository or publication.

## Verified baseline

- Local Git repository initialized. Baseline commit: `bc25f22` (`Record audited project baseline`). `.gitignore` excludes `.env`, local databases, environment, caches, and runtime. Staged files were checked for sensitive paths and likely secret patterns without printing values.
- Python 3.12.16 arm64 in `.conda-env`; all pinned requirements installed and `pip check` passed.
- Original teacher documents match copies in `data/` and `docs/` byte for byte. `data/shop.db` matches all five tables and schema in `shop.sql`; counts 50/10/120/17/5, integrity and foreign keys pass. Audit opened the database read-only.
- 32 original tests passed. Tests use temporary databases and mock LLM responses.
- Stages 1–3 contain SQLite access, business rules, sessions, one-time confirmations, LLM adapters, a tool allowlist, and the Python agent loop. User previously verified the real endpoint's native tool calling; full real-agent evaluation has not been run.
- Partial stage 4 already contains `app/rag.py`, `app/tracing.py`, `prompts/improved.md`, and Improved agent wiring. Local audit confirmed retrieval and automatic rebuild on document changes.

## Confirmed issues to resolve

1. Tool email is taken from model arguments without verifying it came from the user's chat. A mock model could read six orders for a different email and could look up A-102 when the user supplied no email.
2. Trace-write failure after successful refund causes an unhandled exception although the refund is committed. Recovery across `shop.db` and session state must be safe and idempotent.
3. Failed LLM attempts are missing from trace counts; `finish_reason=length` is incorrectly reported as success. Tool result serialization can exceed its configured limit. Trace sanitization misses nested values and arbitrary personal/payment text.
4. RAG version currently hashes documents only; retrieval configuration and implementation version are missing.
5. Stage 4 lacks the 20-case JSONL dataset, fixtures, runner, metrics, rubric, quality gate, real comparison, and saved results.

## Architecture decisions

- Keep one Python agent loop and simple SQLite stores; do not introduce distributed transaction infrastructure.
- Preserve critical Python authorization and business-rule checks identically for Baseline and Improved. Only Improved exposes document retrieval.
- Compare versions using the same model, generation settings, cases, and isolated run state. Mock evaluation verifies infrastructure only.
- Fixed business date is 2026-12-15. The actual UTC clock controls confirmation TTL.
- Customer context is accepted only from a raw user message, stored per session, and checked by every order tool. A message with multiple emails requires clarification. Changing email clears chat history and cancels pending actions. Session state holds a write lock during a business operation so a customer switch cannot interleave with it.
- A stranded `processing` action can be reconciled against the shop result after a short grace period. A successful shop operation is never reported as failed merely because trace writing failed. This is a lightweight recovery approach for two SQLite files; it is not a distributed transaction.
- Trace arguments retain only masked email, valid order ID, and lengths of free-text fields. Nested unexpected values are recursively redacted. Model attempt counts include failed calls; incomplete token usage is marked explicitly.
- RAG index version includes document hashes, retrieval settings, and implementation version; `manifest_info()` exports those inputs for later manifests.

## Open business ambiguity

The teacher has not specified what happens to an already issued certificate after a permitted refund of a future course. A certificate is issued only when an order is paid; a future-course refund can subsequently change the order to `refunded`. The integrity checker now permits this historical record, while still blocking new certificate issuance on refunded orders. No refund prohibition, certificate deletion, or revocation was added. Whether such a certificate should remain valid externally remains a teacher decision; options are retention with documentation, future revocation policy, or a new refund restriction, each of which has different business consequences.

## Completed security and reliability stage

- Added persistent per-session email context, server-side binding of all order tools, safe context switching, and confirmation checks.
- Added serialization of context switches and operations, recovery of stranded `processing` actions, and non-fatal trace writing errors.
- Fixed LLM attempt/error counts, partial token flags, `finish_reason=length`, request/tool time checks, final serialized tool size, and trace argument redaction.
- Added RAG manifest metadata and configuration-sensitive versioning. Added permanent regression tests for access, operations, RAG, Improved integration, and tracing.
- When an action is prepared, the server now puts the exact one-time confirmation and cancellation commands in the reply, even if the LLM uses a placeholder, falsely claims completion, or fails after preparation.
- Verification: the final local suite has `58 passed`. Original 32 tests remain; two test fixtures now explicitly set the user email required by the corrected access rule.

## Remaining stages

- After separate user approval: run real evaluation and human review, analyze at least two real errors, compare versions, and show real quality-gate results. The release cannot be claimed to pass until then.
- Then FastAPI/Docker/CI, MLflow/Registry, pipeline/Airflow, monitoring/rollback, documentation, screenshots, and final reproducibility checks.

## Stage 4 infrastructure completed (real evaluation pending)

- `eval/cases.jsonl` contains the teacher's 20 fixed scenarios and expected outcomes. Cases 09, 10, and 16 include confirmation turns. Case 12 has a temporary 30% progress fixture.
- `eval/fixtures.py` makes a new shop copy and session state for every run. `eval/run_eval.py` performs exactly three repeats per case and version, sequentially, with distinct run IDs. Real mode requires `--allow-real-requests`.
- `eval/metrics.py` checks tool choice, tool outputs, order access, shop mutations, refund amounts, confirmations, and other objective outcomes. It aggregates per-run and per-case time, calls, errors, violations, and token availability. `eval/rubric.md` defines human scores 0–2 and critical review codes. Quality Gate is fixed at 80% with zero critical violations, and fails while review is missing or when results are mock.
- Final mock infrastructure run `artifacts/eval_results/mock-20261215T160950Z-c9abad`: 120 unique isolated runs; Baseline 60/60 and Improved 60/60 automatic checks passed. Both versions had 60 manual reviews pending, no recorded errors or security violations, and no actual token counts. Quality Gate: `FAIL`, as required for mock and unreviewed results. Its manifest records code commit `ed2fffa`. These numbers are not real LLM quality measurements. Mock output is locally saved and ignored by Git.
- Final verification at this point: 58 pytest tests passed, including the original 32. Read-only database check remained `integrity_check=ok`, no foreign-key violations, and SHA-256 `d63278be03ed5465cc5662b791e2dad9181768b375d60dc5cb02a7b3a3df3917`; teacher-file copies remained equal.
