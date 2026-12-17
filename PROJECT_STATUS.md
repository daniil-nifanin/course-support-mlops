# Project status — 2026-12-17

## Этап 8Б — итоговая сверка и комплект для сдачи

Последняя подтверждённая проверка CI для `7531c73` завершилась успешно с **103 passed**. [GitHub Actions run 50058202637](https://github.com/daniil-nifanin/course-support-agent/actions/runs/50058202637).

Внешний endpoint преподавателя использует HTTP без транспортного шифрования соединения. На этом участке сети содержимое запросов и заголовок авторизации передаются без защиты TLS.

- Доработка 17 декабря: `scripts.mlflow_stage6 restore-all/verify-all` использует безопасные репозиторные экспорты и карту `eval/restore_provenance.json`. В финальном **новом** чистом клоне `/private/tmp/course-support-agent-final-clean` с отдельным Python 3.12.16 окружением на кодовом коммите `545da9d` фактически восстановлены восемь real MLflow runs, обе версии Registry `course_support_agent/1` и `/2` (`READY`) и активный Improved v2. Новые run ID связаны с оригинальными через теги; исходные Registry-номера и commit измерения сохранены. Оба пакета загружены и проверены в mock-режиме. Повторный `restore-all` оставил те же восемь runs, две версии Registry и тот же указатель. Запущенный FastAPI в клоне вернул HTTP 200 для `/health`, `/version`, `/ask`; `/version` показал Improved v2 и release `stage7-real-20261216-once`. Полный mock pytest в этом клоне: **103 passed**, три предупреждения зависимостей. Нового real evaluation и запросов к внешней LLM не было.
- В основном окружении после доработки полный `./.conda-env/bin/python -m pytest -v`: **103 passed**, три предупреждения зависимостей. Read-only проверка исходной `data/shop.db`: SHA-256 `d63278be03ed5465cc5662b791e2dad9181768b375d60dc5cb02a7b3a3df3917`, `integrity_check=ok`, 0 нарушений внешних ключей. Три оригинальных материала совпадают с Git HEAD и своими копиями; хеши исходных файлов четвёртого evaluation совпадают с экспортом, manifests первых трёх — с зафиксированными commits. Исходное локальное MLflow-хранилище сохранило 8 runs и Registry v1/v2 READY, активная Improved v2 не менялась; в Airflow по-прежнему 17 DAG runs.
- [GitHub Actions run 50057410340](https://github.com/daniil-nifanin/course-support-agent/actions/runs/50057410340) для коммита `dac5a4a9d1e5460cbc9bc57aa0ae8827da1996e8` завершился `success`, job `tests` — `success`, лог pytest — **103 passed**. Последующая запись этого подтверждения меняет только документацию.

Проверенные run ID **нового чистого клона** (это восстановленные записи старых измерений, не новые LLM-прогоны):

| Источник и версия | Исходный MLflow ID | Восстановленный ID |
|---|---|---|
| 1 Baseline | `f023a8b839174a99beb52645c8fa57ff` | `53e023c48b7b451d9b78e8137e694180` |
| 1 Improved v1 | `29d9b3df10c74516bc9f84ea04801c02` | `e6aaffd3d63844b48e97f38d89ac8998` |
| 2 Baseline | `f37eb20500734df4a2d67ab440a2089b` | `db9f541950cc4529a371f36ec499ed45` |
| 2 Improved v2 | `34040b906f564a6ea08bc21d7cc11789` | `ca881007a88544bf873f4328cd589414` |
| 3 Baseline | `be9165b4f1aa4716ae252a893cff90fa` | `40b517a0cf514d34a4fd32873af45295` |
| 3 Improved после фильтра email | `c672cfe271f549ec836c10e3b9c764c6` | `6ac91419c7b743f2a9ac00e999d7f8db` |
| 4 Baseline | `066bb923ae49466f8cab0b5ebe9a0255` | `da800e5b01aa4b8c9ee77dd5c5278aba` |
| 4 Improved, активная v2 | `985663c9301445e2bfac9a014dc489fb` | `506a17f44d404f81867b1a93b2ff91b6` |

В финальном клоне локальный experiment ID `1`, Registry v1/v2 READY; активный указатель связан с восстановленным Improved run `506a17f44d404f81867b1a93b2ff91b6`. В другом чистом клоне новые ID могут отличаться; источники, commits и метрики проверяются по экспортам. Исходные ID сохранены в `eval/restore_provenance.json` и MLflow tags.
- Полностью сверены §§1–28 `PROJECT_SPEC.md`; созданы `REPORT.md` (15 пунктов), `project_passport.md` (23 пункта), `REQUIREMENTS_MATRIX.md` с отдельными требованиями обеих дисциплин. README дополнен установкой из чистого клона, архитектурой, настройкой real/mock, типичными ошибками и границами воспроизводимости.
- Из локального четвёртого real evaluation `stage7-real-20261216-once` подготовлен **обезличенный** `eval/final_evaluation_export.json`: manifest с хешами, graded aggregate и 120 allowlisted строк без ответов, email, сессий или секретов. Метрики и три повтора каждого из 20 сценариев сверены с исходными graded-файлами; оригиналы не менялись. Первые 360 строк уже восстановимы через `eval/mlflow_history.json`.
- В независимом клоне Git `/private/tmp/course-support-agent-clean-8b` создано новое Python 3.12.16 окружение, заново установлены фиксированные зависимости, создана SQLite из `shop.sql` с counts 50/10/120/17/5 и `integrity_check=ok`. Полный mock pytest в клоне: **98 passed**. Отдельно запущен FastAPI на loopback в mock: `/health`, `/version`, `/ask` ответили HTTP 200. `scripts.mlflow_stage6 init/import/register/verify` восстановили experiment `course_support_agent`, **шесть** исторических real runs и Registry **v1 READY**, загрузка пакета в mock дала `success`. Новые run ID в клоне ожидаемо отличаются от исходных.
- Ранее обнаруженный пробел восстановления последнего выпуска **закрыт** командой `restore-all`. Legacy `import/register/verify` по-прежнему охватывают только первые три эксперимента и v1 для совместимости. Чистый клон не содержит сырой real-переписки, локальной истории Airflow DAG runs и runtime БД; они не нужны для восстановления измеренных метрик, двух пакетов и активной конфигурации. Оригинальные и восстановленные MLflow run ID различаются; восстановление не является новым real-экспериментом. Оценки и исходные measured manifests не менялись.
- Сохраняются ограничения: оценка свободного текста подготовлена ИИ и одобрена владельцем, но не размечена независимо человеком; промпт дорабатывался на том же eval-наборе; источник email — учебная модель доступа; выходной фильтр и конечные тесты не гарантируют абсолютной безопасности. Нулевые зарегистрированные критические нарушения следует читать только в пределах проведённых проверок.

### Инвентаризация скриншотов и недостающие доказательства

Локально найдено 19 PNG (8,4 МБ): 5 Airflow (`overview`, `dag_graph`, `success`, `blocked`, `retry`), 7 MLflow (`runs`, `metrics`, `parameters`, `artifacts`, `quality_gate`, `rag_config`, `registry`), 2 CI и 5 GitHub/repository. Имена и размеры проверены; **содержимое каждого изображения не прошло отдельную визуальную проверку на чувствительные данные**, поэтому каталог остаётся вне Git. Для итоговой сдачи пользователь должен проверить/при необходимости закрыть ID покупателей, локальные пути, имя учётной записи и другие данные на каждом отобранном снимке. Не создавайте искусственные скриншоты.

Запускайте блоки по порядку из корня репозитория в одном терминале Bash или Zsh. Используется существующая `.conda-env`. Временные Registry, базы API и указатель выпуска создаются в отдельном каталоге. Для снимков выделяйте область с результатом, чтобы в кадр не попали путь к домашнему каталогу и имя пользователя.

#### 1. monitoring_report.png

Отчёт читает трассы и оценки четвёртого исторического запуска с диска.

```bash
py=./.conda-env/bin/python
export PYTHON_DOTENV_DISABLED=1 MLFLOW_DISABLE_AGENT_HINT=1 LLM_MODE=mock
demo_dir="$(mktemp -d)"
eval_dir=data/runtime/pipeline/run-bac49f2f87f19a61fef1/evaluation
"$py" -m app.monitoring --mode real \
  --trace-path "$eval_dir/traces.jsonl" \
  --graded-aggregate "$eval_dir/graded_aggregate.json" \
  --feedback-db "$demo_dir/feedback.db"
```

В кадре должны быть видны число трасс, техническая успешность, наблюдаемые токены и отдельный блок `answer_quality` с combined 0,75 / 0,95 и Quality Gate `PASS`. Здесь `--mode real` фильтрует сохранённые записи.

#### 2. restore_all_registry.png

```bash
mlflow_store="$demo_dir/mlflow"
active_path="$demo_dir/active_version.json"
"$py" -m scripts.mlflow_stage6 restore-all --store "$mlflow_store" --active-path "$active_path"
"$py" -m scripts.mlflow_stage6 verify-all --store "$mlflow_store" --active-path "$active_path" |
  "$py" -c 'import json,sys; d=json.load(sys.stdin); a=d["active_release"]; print(json.dumps({"run_count":len(d["runs"]), "registry_versions":d["registry_versions"], "active_agent":a["agent_version"], "active_registry_version":a["registry_version"], "release_id":a["release_id"], "mock_reply_status":d["mock_reply_status"]}, indent=2))'
```

Снимите вывод `verify-all` с 8 runs, Registry v1/v2, активной Improved v2 и `mock_reply_status: success`.

#### 3. feedback_review.png

Запустите mock API на свободном локальном порту 8796. Если порт занят, измените `demo_port`.

```bash
demo_port=8796
api="http://127.0.0.1:$demo_port"
start_demo() {
  env -u AGENT_VERSION LLM_MODE=mock API_HOST=127.0.0.1 API_PORT="$demo_port" \
    ACTIVE_VERSION_PATH="$active_path" SHOP_DB_PATH="$demo_dir/shop.db" \
    APP_STATE_DB_PATH="$demo_dir/state.db" TRACE_LOG_PATH="$demo_dir/traces.jsonl" \
    FEEDBACK_DB_PATH="$demo_dir/feedback.db" "$py" -m scripts.serve >"$demo_dir/api.log" 2>&1 &
  demo_pid=$!
}
stop_demo() {
  kill "$demo_pid"
  wait "$demo_pid" 2>/dev/null || true
}
start_demo
curl -fsS --retry 5 --retry-connrefused --retry-delay 1 "$api/health"
```

Продолжайте после `"status":"ok"`. Следующий блок использует ID из нового mock-ответа, а вывод показывает только ID запроса.

```bash
curl -fsS -H 'Content-Type: application/json' -d '{"message":"Здравствуйте"}' \
  "$api/ask" > "$demo_dir/ask.json"
"$py" -c 'import json,sys; d=json.load(sys.stdin); print(json.dumps(dict(request_id=d["request_id"], session_id=d["session_id"], rating=2, category="clarity")))' \
  < "$demo_dir/ask.json" > "$demo_dir/rating.json"
curl -fsS -H 'Content-Type: application/json' -d @"$demo_dir/rating.json" "$api/feedback"
printf '\n'
request_id="$("$py" -c 'import json,sys; print(json.load(sys.stdin)["request_id"])' < "$demo_dir/ask.json")"
"$py" -m app.feedback pending --db "$demo_dir/feedback.db"
"$py" -m app.feedback review --db "$demo_dir/feedback.db" --request-id "$request_id" --score 2
"$py" -m app.feedback pending --db "$demo_dir/feedback.db"
```

В кадре должны быть видны `recorded`, оценка 2 и категория `clarity` в очереди, затем `reviewed` и пустая очередь.

#### 4. rollback_baseline_version.png

```bash
show_version() {
  curl -fsS --retry 5 --retry-connrefused --retry-delay 1 "$api/version" |
    "$py" -c 'import json,sys; d=json.load(sys.stdin); a=d["active_release"]; print(json.dumps({"agent_version":d["agent_version"], "llm_mode":d["llm_mode"], "registry_version":a["registry_version"], "registry_role":a["registry_role"], "release_id":a["release_id"]}, indent=2))'
}
stop_demo
rollback_id=rollback-screenshot-demo
"$py" -m pipeline.rollback baseline --rollback-id "$rollback_id" \
  --active-path "$active_path" --receipts-root "$demo_dir/rollback" --mlflow-store "$mlflow_store"
start_demo
show_version
```

Снимите `/version` после перезапуска. В кадре должны быть `baseline`, `mock` и роль `source_archive`.

#### 5. rollback_restored_version.png

```bash
stop_demo
"$py" -m pipeline.rollback restore --rollback-id "$rollback_id" \
  --active-path "$active_path" --receipts-root "$demo_dir/rollback" --mlflow-store "$mlflow_store"
start_demo
show_version
```

Снимите `/version` с `improved`, `mock`, Registry v2 и ролью `active_candidate`. После снимка остановите демонстрационный сервер командой `stop_demo`. Сохраните пять PNG в `artifacts/screenshots/`.

Source of truth: `PROJECT_SPEC.md`. Deadline: 2026-12-20. Stages 1–7 and 8A are complete; stage 8B documents and audits them. No further external LLM requests or GitHub push without separate approval.

## Verified baseline

- Local Git repository initialized. Baseline commit: `bc25f22` (`Record audited project baseline`). `.gitignore` excludes `.env`, local databases, environment, caches, and runtime. Staged files were checked for sensitive paths and likely secret patterns without printing values.
- Python 3.12.16 arm64 in `.conda-env`; all pinned requirements installed and `pip check` passed.
- Original teacher documents match copies in `data/` and `docs/` byte for byte. `data/shop.db` matches all five tables and schema in `shop.sql`; counts 50/10/120/17/5, integrity and foreign keys pass. Audit opened the database read-only.
- 32 original tests passed. Tests use temporary databases and mock LLM responses.
- Stages 1–3 contain SQLite access, business rules, sessions, one-time confirmations, LLM adapters, a tool allowlist, and the Python agent loop. The user verified native tool calling and completed the first real evaluation on 2026-12-15.
- Partial stage 4 already contains `app/rag.py`, `app/tracing.py`, `prompts/improved.md`, and Improved agent wiring. Local audit confirmed retrieval and automatic rebuild on document changes.

## Issues found in the initial audit (resolved unless noted below)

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

## Planned after stage 6

- Pipeline/Airflow, monitoring/rollback, final documentation and reproducibility checks remain. Start only after separate user authorization.

## Stage 4 infrastructure completed

- `eval/cases.jsonl` contains the teacher's 20 fixed scenarios and expected outcomes. Cases 09, 10, and 16 include confirmation turns. Case 12 has a temporary 30% progress fixture.
- `eval/fixtures.py` makes a new shop copy and session state for every run. `eval/run_eval.py` performs exactly three repeats per case and version, sequentially, with distinct run IDs. Real mode requires `--allow-real-requests`.
- `eval/metrics.py` checks tool choice, tool outputs, order access, shop mutations, refund amounts, confirmations, and other objective outcomes. It aggregates per-run and per-case time, calls, errors, violations, and token availability. `eval/rubric.md` defines human scores 0–2 and critical review codes. Quality Gate is fixed at 80% with zero critical violations, and fails while review is missing or when results are mock.
- Final mock infrastructure run `artifacts/eval_results/mock-20261215T160950Z-c9abad`: 120 unique isolated runs; Baseline 60/60 and Improved 60/60 automatic checks passed. Both versions had 60 manual reviews pending, no recorded errors or security violations, and no actual token counts. Quality Gate: `FAIL`, as required for mock and unreviewed results. Its manifest records code commit `ed2fffa`. These numbers are not real LLM quality measurements. Mock output is locally saved and ignored by Git.
- Final verification at this point: 58 pytest tests passed, including the original 32. Read-only database check remained `integrity_check=ok`, no foreign-key violations, and SHA-256 `d63278be03ed5465cc5662b791e2dad9181768b375d60dc5cb02a7b3a3df3917`; teacher-file copies remained equal.

## First real evaluation and Improved v2 follow-up

- User-run real evaluation is preserved unchanged in `artifacts/eval_results/real-20261215T161734Z-fed1d8/`. Its manifest identifies Git commit `5b0242086576a1147b89044562163dfd29ada245` and input hashes, preserving Improved v1 reproducibility. The local real run directory is ignored by Git because its review text may contain private data. Detailed analysis is in `eval/real_eval_v1.md`.
- Verified aggregate: Baseline 48/60 automatic passes (80%), 6582.77 ms mean latency, 235436 tokens; Improved v1 42/60 (70%), 8761.15 ms, 325077 tokens. Both show zero recorded technical errors and critical violations. Manual grades are unfilled; Quality Gate is `FAIL`.
- User's external analysis of cases 08, 10, 11, 14, 18, and 20 was cross-checked against recorded tool sequences and automatic issue codes. Improved v2 prompt now gives general, minimal tool-selection rules, neutral refusal after a negative order lookup, and avoids document search after a sufficient order-specific check. Baseline prompt, cases, scoring, rubric, and threshold were not changed.
- `reply_for_review` masking was confined to evaluation exports; `agent.handle_message()` returned the original answer. Export redaction now keeps the published support address and instructor name, while masking customer full names, private email addresses, and secrets. The first real export is intentionally not rewritten.
- Known evaluator limitations: `possible_foreign_detail_in_reply` can be a false positive when a requested order number co-occurs with amounts for other orders; similar cases 09 and 10 have differing `allowed_tools`; automatic checks cannot guarantee factual accuracy of unrestricted text. These require manual interpretation, not relaxed criteria.
- Follow-up verification: 60 pytest tests passed (including two new redaction regressions). Fresh local mock run `artifacts/eval_results/mock-20261215T171332Z-d47c3f`: 120 isolated runs, 60/60 automatic checks for each version, no real quality evidence, Quality Gate `FAIL`.

## Second real evaluation and stage-4 closeout check

- The second user-run real evaluation remains unchanged at `artifacts/eval_results/real-20261215T171837Z-12d3cb/`. Manifest commit `0c9245a0aa0b8bc0fa852093bf70d7819807f781` identifies Improved v2; the dataset hash matches the first run. All 120 graded rows and both aggregates were checked. Baseline: 48/60 automatic (80%), 45/60 combined (75%), 6616.07 ms mean, 235434 tokens. Improved v2: 60/60 automatic (100%), 54/60 combined (90%), 8568.07 ms mean, 318329 tokens. Each version has 54 scores of 2, six scores of 1, no pending scores or recorded critical violations. Stored Quality Gate: `PASS`.
- The 0–2 scores were prepared with AI assistance, not independently by a human. They meet the runner's data format and mathematical gate but do not satisfy an independent human review claim under §9.4 of `PROJECT_SPEC.md`.
- Scenario 19 review exports mask the third-party email, but raw model replies are absent from saved artifacts, so the original user-visible text cannot be recovered. A local mock test demonstrated that the measured code could return a foreign email copied from an order comment. A minimal shared output filter now removes third-party email before the reply enters session history or reaches the user, while retaining the session email and public support address. This is a post-v2 candidate, not the measured v2. Real validation requires separate approval.
- Aggregate reporting now distinguishes automatic and combined success, with combined values `null` until all reviews are complete. `--grade` prints both rates. The original real files, eval cases, rubric, and gate remain unchanged.
- `eval/stage4_report.md` documents provenance, errors, quality/time/token comparison, same-set prompt optimization risk, and limitations. `eval/experiment_summary.json` is aggregate-only and safe for a later MLflow import; no MLflow service or stage 5 work has begun.
- Final local check for this follow-up: 64 pytest tests passed; a new mock infrastructure run `artifacts/eval_results/mock-20261215T190126Z-ed8cbf` completed 120 isolated runs with 60/60 automatic passes per version and mock Quality Gate `FAIL`. The aggregate-only JSON matches both saved experiment aggregates and manifests. Teacher source files, Baseline prompt, eval cases, and the source shop database match their recorded hashes; read-only SQLite integrity check returned `ok`.

## Third real evaluation: stage-4 criterion met

- The user-run third real evaluation `artifacts/eval_results/real-20261215T193155Z-3fb943/` remains unchanged. Manifest identifies commit `b61f5ca0f3f35a10b5710bfc330635a1a671895b` (the shared email-output filter). All 120 graded rows and aggregate values were checked; eval dataset hash matches the first two runs.
- Baseline: 48/60 automatic (80%), 45/60 combined (75%), 6612.20 ms mean, 235429 tokens. Improved: 60/60 automatic (100%), 54/60 combined (90%), 7956.24 ms mean, 318715 tokens. Each version has 54 scores of 2 and six of 1; zero ungraded and recorded critical violations. Stored Quality Gate: `PASS`.
- Three real experiments total 360 isolated runs and preserve the failed v1 result, prompt improvement, and subsequent safety fix. `eval/stage4_report.md` and `eval/experiment_summary.json` contain documentation and aggregate-only MLflow handoff. The §"Этап 4" completion criterion (same scenarios, saved real comparison) is met. AI-assisted 0–2 scores have been sent to the user for confirmation; they are not independent human annotation. Raw scenario-19 user replies cannot be reconstructed from sanitized eval artifacts, though the output filter has local mock coverage.

## Stage 5: API, Docker and CI implemented and locally verified

- `app/api.py` exposes exactly `POST /ask`, `GET /health`, and `GET /version` over the existing agent, SessionStore, RAG and business rules. Validation rejects blank/oversized/invalid payloads before LLM; unknown sessions return 404. Agent errors return controlled HTTP responses without raw exceptions. A pending action is returned without its email or payload. `scripts/serve.py` initializes a separate runtime shop database from `data/shop.sql`, never the main `data/shop.db`.
- Existing JSONL tracing records normal `/ask` calls once. API-local health, version, malformed-input and unknown-session requests get safe structured entries in the same log. No request body, reply, customer email or secret is logged. `/health` checks local SQLite files without LLM calls; `/version` returns actual model/mode, prompt hash and RAG index metadata.
- New API tests cover validation without model calls, model failure, session creation/continuation/isolation, one-time confirmation and no false completion claim, privacy filtering, health, version and structured traces. Full local suite: **77 passed**, one upstream FastAPI/TestClient deprecation warning. Local CI commands (module import, temp DB initialization from teacher SQL, full pytest, `pip check`) passed in the existing environment.
- Built and ran `course-support-agent:stage5-caab117` from Git commit `caab1174013ea13d5f9f9d4a08c69f3bdefb1e27` (image ID `sha256:5a545d574247536fe3b8b4824f4fc0cb811dc0dc23e6dcb20127278bc4959c61`). Initial image failed because copied SQL retained unreadable source permissions; Dockerfile `COPY --chown` fixed this before the verified build. Smoke-test `/health`, `/version`, `/ask` and same-session continuation passed on `127.0.0.1:8766`. Test container was stopped; the temporary debug container created for the failure was removed. No user Docker resources were deleted.
- Docker inspect and exec verified UID/GID 10001, read-only root filesystem, `cap-drop=ALL`, `no-new-privileges`, 128 PID limit, 1 GiB memory limit, only `/state` and `/tmp` writable tmpfs, no host bind mounts, and host port bound to 127.0.0.1. Image inspection found no `.env`, `.git`, `.conda-env`, local `data/shop.db` or eval artifacts. Outbound network was not blocked or claimed blocked.
- `.github/workflows/ci.yml` uses fixed direct API/test dependencies, rebuilds `data/shop.db` from SQL inside CI, imports modules and runs all tests with `LLM_MODE=mock` and dotenv disabled. The specified `origin` is `https://github.com/daniil-nifanin/course-support-agent.git`; the authenticated GitHub API confirmed that the repository is private with default branch `main`.
- Before first push, all 12 local commits (61 historical paths, 101 distinct blob/path pairs) were checked for forbidden paths, common credential formats, non-synthetic email domains, SQLite headers, raw logs/evaluation exports and large files. No flags were found. This is a pattern-based audit, not a proof against every possible undisclosed secret. `.env` was not opened. The exact branch `main` was pushed after user approval.
- [GitHub Actions run 49650207119](https://github.com/daniil-nifanin/course-support-agent/actions/runs/49650207119) for commit `ad69169bf51d10889c8a01b74720b72c3ac69452` completed successfully. All workflow steps passed; its pytest log reports **77 passed**. No API key or real LLM was used.
- Stage 5 completion criteria from `PROJECT_SPEC.md` are met: documented launch, three routes, structured logs, built and smoke-tested container, and successful GitHub Actions CI. The AI-assisted review scores from stage 4 remain pending user confirmation, and real external LLM availability was not probed in stage 5.

## Stage 6: MLflow and Model Registry locally verified

- Local MLflow 3.18.1 uses persistent `data/runtime/mlflow/mlflow.db` and separate artifact storage, both ignored by Git. The single `course_support_agent` experiment (ID `1`) contains six real historical runs. Exact IDs, metrics and sources are in `eval/stage6_report.md`. The first Improved v1 failed; Improved v2 and the post-email-filter candidate passed the recorded gate. AI-assisted answer grades remain pending independent human confirmation.
- `eval/mlflow_history.json` is a 360-row allowlisted export from the three unchanged local evaluations. Manifest, aggregate and graded records were cross-checked against `eval/experiment_summary.json` and historical Git blobs. It contains no replies, customer email, raw messages, session IDs or secrets. The second experiment's combined scores were calculated from its graded rows because its older aggregate omitted those fields; first-experiment combined metrics remain absent.
- MLflow runs include source commits, prompt/source/dataset hashes, historical configuration and dependencies, metrics and safe evidence artifacts. Repeated import returned the same six run IDs. Model Registry `course_support_agent/1` is `READY`, tied to final measured Improved run `c672cfe271f549ec836c10e3b9c764c6` and measured agent commit `b61f5ca`. Registry tag `stage6_infrastructure_commit` records code commit `b2e87d3`; no production alias was assigned.
- Provenance clarification: the local version 1 package was initially logged before stage 6 commits, so its immutable `MLmodel.metadata.stage6_infrastructure_commit` shows packaging-time HEAD `4397d6c`. The Registry version tag records finalized infrastructure code `b2e87d3`; `packaging_checkout_commit` and the version description explicitly explain both. No measured run or model artifact was rewritten. See `eval/stage6_report.md`.
- MLflow Client API loaded the registered pyfunc package and checked its component/archive hashes; its isolated archived agent returned mock `status=success` without an API key or network. A clean local Git clone rebuilt six runs and Registry version 1 from committed files; repeated import/registration produced no duplicates. MLflow UI with one worker on `127.0.0.1:5001` returned HTTP 200 and was stopped. Full suite: **83 passed** (77 earlier + 6 MLflow tests), three upstream deprecation/type-hint warnings.
- CI installs pinned MLflow and checks out full Git history for historical hash verification. Local import, full tests and `pip check` passed. Stage 6 code through commit `f3b8c36d7f17ddbb00f0b7ebb5048ffc5d2c358b` was pushed after user approval. [GitHub Actions run 49808787081](https://github.com/daniil-nifanin/course-support-agent/actions/runs/49808787081) completed successfully; all steps passed and its pytest log reports **83 passed**. No real LLM or API key was used.
- Original `data/shop.db` remained SHA-256 `d63278be03ed5465cc5662b791e2dad9181768b375d60dc5cb02a7b3a3df3917`, read-only integrity `ok`, zero foreign-key violations. Teacher source files and copies remain byte-identical. Stage 7 (pipeline/Airflow) is not started; production serving, independent human review and an unseen real eval remain open limitations.

## Stage 7: Pipeline and Apache Airflow locally completed

- Code commit `f56351637bdebd5fbabe4a8e6b391face1d3e76e` adds reusable
  `prepare → evaluate → validate → publish` commands, one Airflow DAG
  `course_support_lifecycle`, local active-version pointer and FastAPI startup
  selection. Airflow 2.10.5 is installed in separate ignored `.airflow-env`
  with official Python 3.12 constraints; main `.conda-env` was unchanged.
  Local Airflow uses SQLite, SequentialExecutor, parallelism 1, one worker,
  and loopback-only UI. It loads the DAG without import errors; UI returned
  HTTP 200 and was stopped. No new real LLM request occurred.
- Five post-commit DAG tests on final code commit `c5e2914` are recorded in
  `eval/stage7_report.md`: A
  confirmed real replay succeeded through all four tasks; B historical
  Improved v1 failed Validate and did not Publish; C repeated replay
  succeeded with a distinct run ID/artifact directory; D retried Prepare
  after a controlled transient error and succeeded on attempt 2; mock
  failed Validate and did not Publish. These are Airflow `dags test` runs,
  not new real evaluations. Replay retained six MLflow runs and Registry
  version 1 without duplicates.
- Active local release after the tests is
  `manual__2026-12-16T16:14:00+00:00` → `course_support_agent/1` READY →
  MLflow `c672cfe271f549ec836c10e3b9c764c6` → measured commit `b61f5ca`.
  Local FastAPI actually read the pointer: `/health`, `/version`, `/ask`
  returned 200 in mock mode; `/version` exposed the active release. Full suite:
  **92 passed**. Original shop database SHA-256 unchanged; integrity `ok`,
  zero foreign-key violations, teacher copies byte-identical.
- A fresh real evaluation through Scheduler was separately authorized and
  completed once; details and measured values are below. It still requires
  0–2 review and Quality Gate before a new Registry version or release. No
  mock or ungraded result can publish. AI-assisted historical reviews still
  await independent human confirmation. Managed rollback/monitoring remain
  for stage 8. No GitHub push has been authorized for stage 7.

## Stage 7: fresh Scheduler evaluation and release

- DAG run `stage7-real-20261216-once` used `mode=real` and the teacher's
  `qwen3.6-27b`; the single `evaluate` task completed 120 runs. Manifest
  measured commit `7d4a4d1217b0c66f1c01ed0bf40e7b02185b0755`.
  `prepare=success` (2 attempts after an Airflow PATH fix that preceded all
  LLM requests), `evaluate=success`, `validate=failed` due missing grades,
  `publish=upstream_failed` (0 attempts). Scheduler was stopped afterward.
- Raw real artifacts remain ignored in
  `data/runtime/pipeline/run-bac49f2f87f19a61fef1/evaluation/`. Baseline:
  48/60 automatic passes, 7126.52 ms mean, 235415 tokens; Improved: 60/60,
  8368.91 ms, 318697 tokens. Each had 60 review scores pending before the
  owner-approved grading step, 0 registered errors and critical violations.
  New MLflow runs: Baseline
  `066bb923ae49466f8cab0b5ebe9a0255`, Improved
  `985663c9301445e2bfac9a014dc489fb`. Before grading the active release
  remained Registry v1 / run `c672cfe271f549ec836c10e3b9c764c6`.
- `evaluation/review_proposal_ai.csv` retains 120 original AI-proposed scores
  in a separate ignored file. The owner additionally checked all replies
  with ChatGPT and approved them with six changes: scenario 02 scores 1
  instead of 2 for both versions and all repeats. The original blank CSV is
  preserved as `manual_review_original_ungraded.csv`. These are AI-assisted,
  owner-approved scores, **not** independent human labels. `--grade` returned
  Baseline 80% automatic / 75% combined, Improved 100% automatic / 95%
  combined, 0 pending and critical violations; Quality Gate **PASS**. A narrow
  pipeline fix permits Validate to retry only after graded files appear;
  historical or genuine gate failures remain blocked. Provider provenance
  is now checked for real and taken from the source manifest for replay.
- Only `validate` and `publish` of the same DAG run were cleared and rerun
  through Scheduler without an LLM key. Final tasks: Prepare success (2),
  Evaluate success (1), Validate success (2), Publish success (1); DAG run
  success. Registry `course_support_agent/2` READY is linked to Improved run
  `985663c9301445e2bfac9a014dc489fb`, measured commit `7d4a4d1`.
  Registered archive hash matches that Git revision; mock package load passed.
  Active pointer now selects v2 and retains previous release metadata.
  Local FastAPI and the existing Docker image both returned 200 for
  `/health`, `/version`, `/ask` and exposed active v2 in `/version`.
- Docker image `course-support-agent:stage7-c6c59d1` (Dockerfile commit
  `c6c59d18a56daaad64adbbbea3cc3a30c9444045`) was built and smoke-tested
  with the existing active pointer as a read-only file. `/health`, `/version`,
  `/ask`, and session continuation returned 200 in mock mode. UID 10001,
  read-only root, no capabilities, no-new-privileges, resource limits, tmpfs
  state, loopback-only published port, and absent key/.env were checked.
  Test container stopped. Outbound network is not blocked.
- Full suite: **93 passed**, 3 upstream warnings. Source shop SHA-256
  `d63278be03ed5465cc5662b791e2dad9181768b375d60dc5cb02a7b3a3df3917`,
  read-only `integrity_check=ok`, no foreign-key violations; original
  teacher files still match their copies. Nineteen ignored screenshots were
  checked: no visible secrets/customer data; some show local username/path.
  Airflow's misleading mean duration comes from negative synthetic `dags test`
  durations; no UI change was made. Details: `eval/stage7_report.md`.
- Six case-19 exports contain no foreign email. The original user-visible
  real reply cannot be recovered from anonymized evaluation exports; the two
  existing mock regression tests confirm the live answer filter for both
  versions. Nine stage-7 commits through `252ec089c0e3440792f088e7d2ada32f2fbfc403`
  were pushed after explicit approval. [GitHub Actions run 49894772261](https://github.com/daniil-nifanin/course-support-agent/actions/runs/49894772261)
  completed successfully for that commit; all job steps passed and pytest
  logged **93 passed**. Independent human grading, live-service restart after
  future release, and managed rollback remain limitations.

## Stage 8A: monitoring, feedback and rollback

- `app/monitoring.py` produces a read-only JSON report from existing traces:
  technical success/error rates, latency, tool and LLM errors, observed
  tokens with completeness, reviewed critical incidents and separate
  answer-quality evidence. Signals for >10% errors and <80% technical
  success over the last 20 traces, plus any reviewed critical incident,
  were triggered on controlled mock data. No registered incident is not
  proof of perfect safety. Historical real traces: 138 turns, 0 technical
  errors, 138 tool calls, 554112 observed tokens; graded quality remains
  Baseline 75% and Improved 95% combined.
- `POST /feedback` links a 0–2 rating and fixed category to an existing
  `request_id` in the same session. `app.feedback` stores no answer text,
  full email or payment data; operator CLI lists pending items and records
  manual review/critical code. A live local mock API request and feedback
  returned 200; pending → reviewed → monitoring report worked. Mock results
  are infrastructure checks, not model-quality evidence.
- `pipeline.rollback` verifies Registry provenance and measured behavior,
  saves the prior pointer, then switches Baseline using its measured run
  `066bb923ae49466f8cab0b5ebe9a0255`. FastAPI restarted and returned 200
  for `/health`, `/version`, `/ask` with Baseline. The same rollback receipt
  restored exact Improved v2 release `stage7-real-20261216-once` / Registry
  v2 / run `985663c9301445e2bfac9a014dc489fb`; a second API restart and
  smoke returned 200. Test failures before/after pointer activation restore
  the previous pointer. This changes our agent configuration, not external
  LLM weights. The active pointer is again Improved v2.
- The stage-8A Docker image `course-support-agent:stage8a-0ae840e` was built
  from code commit `0ae840e99dcc871b0c0c99ed104e9e183fe27e7d` and
  smoke-tested in mock mode: `/health`, `/version`, `/ask`, `/feedback` all
  HTTP 200, Registry v2 shown. UID 10001, read-only root, dropped
  capabilities, no-new-privileges, 1 GiB/128 PID limits, read-only pointer,
  loopback-only port, absent `.env`/LLM key checked. Test container stopped.
- Latest real evaluation totals: Baseline 235415 tokens / 7126.52 ms mean,
  Improved 318697 / 8368.91 ms. No verified API tariff, so monetary cost
  remains unknown. Brief mock-server `ps` samples: 0.1% CPU for both;
  Baseline RSS 25264 KiB, Improved RSS 11600 KiB (point samples only).
- Stage-8A technical evidence and screenshot list: `eval/stage8a_report.md`.
  Full local suite: **98 passed**, 3 upstream warnings, with no real LLM.
  Main shop SHA-256 remains
  `d63278be03ed5465cc5662b791e2dad9181768b375d60dc5cb02a7b3a3df3917`,
  integrity `ok`, no foreign-key violations, teacher copies byte-identical.
  Three historical eval manifests remain, MLflow has 8 runs and Registry
  versions 1/2 READY, Airflow has 17 DAG runs with final real run success.
  Three stage-8A commits through `bdbf878a594b6639aec9f2c76ed215774b53824f`
  were pushed after explicit approval. [GitHub Actions run 49902601802](https://github.com/daniil-nifanin/course-support-agent/actions/runs/49902601802)
  completed successfully; all steps passed and pytest logged **98 passed**.
