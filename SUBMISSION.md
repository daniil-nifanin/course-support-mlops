# Комплект сдачи — PoML · жизненный цикл ML/LLM-моделей

Общая кодовая база обеих дисциплин зафиксирована на коммите `8e203ff`. Комплекты различаются назначением документов и подборкой доказательств. Эксперименты, код и Git-происхождение общие.

- Основной документ — [project_passport.md](project_passport.md). Дополнение — [REPORT.md](REPORT.md) с методикой, метриками и ошибками.
- Запуск, тесты и сценарии демонстрации — [README.md](README.md). По каждому требованию приведены реализация, проверка, доказательство и статус. [Матрица требований](REQUIREMENTS_MATRIX.md).
- Вместе с комплектом передаётся репозиторий с полной Git-историей, исходниками, тестами, CI, Docker, SQL, материалами курсов и промптами. Измеренные ревизии MLflow сверяет по историческим Git-объектам.
- В Git сохранены [20 сценариев](eval/cases.jsonl), [рубрика](eval/rubric.md), [эксперименты 1–3](eval/mlflow_history.json), [эксперимент 4](eval/final_evaluation_export.json) и [карта происхождения](eval/restore_provenance.json). Оценки свободного текста подготовлены ИИ и согласованы владельцем. Независимой человеческой разметки нет.
- Исторический CI общей кодовой базы на `8e203ff` прошёл 103 теста. [GitHub Actions run 50126443957](https://github.com/daniil-nifanin/course-support-agent/actions/runs/50126443957).

## Скриншоты

20 PNG, визуально проверенных владельцем, скопированы в `artifacts/screenshots/poml/`. Передайте эту папку отдельным приложением к репозиторию. Она исключена из Git, поэтому при клонировании подборка требует отдельной передачи. Скриншоты GitHub показывают исходный приватный репозиторий. Остальные свидетельства иллюстрируют общие измерения и инфраструктуру.

| Критерий | Файлы в локальной подборке |
|---|---|
| Оценка, версии и выпуск | `mlflow_metrics.png`, `mlflow_runs.png`, `mlflow_parameters.png`, `mlflow_artifacts.png`, `mlflow_quality_gate.png`, `mlflow_registry.png`, `restore_all_registry.png` |
| Airflow и исполнение pipeline | `airflow_overview.png`, `airflow_dag_graph.png`, `airflow_success.png`, `airflow_blocked.png`, `airflow_retry.png` |
| Мониторинг и rollback | `monitoring_report.png`, `rollback_baseline_version.png`, `rollback_restored_version.png`, `feedback_review.png` |
| RAG и конфигурация | `mlflow_rag_config.png` |
| Проверки CI и репозиторий | `Actions_CI.png`, `last_CI_results.png`, `repository_main.png` |
