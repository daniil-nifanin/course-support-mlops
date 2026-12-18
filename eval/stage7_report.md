# Доказательства запуска pipeline и выпуска

DAG `course_support_lifecycle` выполняет Prepare, Evaluate, Validate и Publish. В replay результаты берутся из сохранённых измерений. Validate проверяет происхождение и Quality Gate. Publish проверяет Registry, сохраняет предыдущий указатель и выполняет smoke-test в mock-режиме.

Таблица содержит наблюдения `dags test` на коммите `c5e29143244d7c4f9a7993eafb1b977896cff1f4`. Во всех строках новых запросов к LLM было 0.

| Сценарий | Airflow run ID | prepare | evaluate | validate | publish | Наблюдение |
|---|---|---|---|---|---|---|
| A, подтверждённый replay | `manual__2026-12-16T16:11:00+00:00` | success, 1 | success | success | success | Выпущен Registry v1; источник — третий real eval, новых LLM-запросов 0. |
| B, прежний Improved v1 | `manual__2026-12-16T16:12:00+00:00` | success | success | failed | upstream_failed, 0 попыток | `historical_quality_gate_failed_or_ungraded`; указатель не менялся. |
| C, тот же replay повторно | `manual__2026-12-16T16:13:00+00:00` | success | success | success | success | Новый каталог и release ID; предыдущий release — A. |
| D, контролируемый retry | `manual__2026-12-16T16:14:00+00:00` | success, **2 попытки** | success | success | success | Первая попытка Prepare дала `controlled_transient_prepare_failure`; Airflow повторил задачу; предыдущий release — C. |
| Mock, запрет выпуска | `manual__2026-12-16T16:15:00+00:00` | success | success | failed | upstream_failed, 0 попыток | `mock_results_cannot_authorize_release`; release остался D. |

Replay A, C и D сохранили отдельные каталоги и release ID. В хранилище этой проверки осталось шесть MLflow runs и одна версия Registry. Конфигурация Airflow — 2.10.5, SequentialExecutor, SQLite, один активный запуск и одна активная задача.

## Четвёртое измерение и выпуск

Scheduler выполнил запуск `stage7-real-20261216-once` на коммите `7d4a4d1217b0c66f1c01ed0bf40e7b02185b0755`. Измерено 120 прогонов на `qwen3.6-27b`. Исходные ID MLflow: Baseline `066bb923ae49466f8cab0b5ebe9a0255`, Improved `985663c9301445e2bfac9a014dc489fb`.

| Метрика | Baseline | Improved |
|---|---:|---:|
| Auto | 48/60 (80%) | 60/60 (100%) |
| Combined | 45/60 (75%) | 57/60 (95%) |
| Среднее время сценария, мс | 7126,52 | 8368,91 |
| Токены | 235415 | 318697 |
| Вызовы LLM / инструментов | 123 / 69 | 123 / 69 |

Оценки подготовлены ИИ и согласованы владельцем. В сценарии 02 владелец уточнил оценку до 1 для всех повторов обеих версий. Независимой человеческой разметки нет. Зарегистрированных критических нарушений — 0. Gate — PASS.

После добавления оценок Scheduler повторил только Validate и Publish. Evaluate остался с одной попыткой. Registry `course_support_agent/2` получил статус READY и связан с Improved run и измеренным коммитом. Mock FastAPI и контейнер вернули 200 на `/health`, `/version` и `/ask`. `/version` показал Registry v2 и выпуск `stage7-real-20261216-once`.

[Экспорт с manifest и результатами](final_evaluation_export.json) · [происхождение](restore_provenance.json) · [итоговый документ](../project_passport.md).
