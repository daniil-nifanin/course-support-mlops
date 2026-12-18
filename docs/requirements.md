# Таблица соответствия

Критерии сверены с полным заданием. Статус «частично» отмечает предел доступных доказательств. В CI коммита `632ff97` прошли 103 теста. [GitHub Actions](https://github.com/daniil-nifanin/course-support-mlops/actions/runs/50311084153).

| Требование преподавателя | Реализация | Как проверено | Фактический результат | Подтверждение | Статус |
|---|---|---|---|---|---|
| Задача, пользователь и путь Б | `project_passport.md` §§1–2, внешний LLM adapter | Сверка конфигурации и отчёта | Магазин курсов; внешний `qwen3.6-27b` | [паспорт](../project_passport.md) | выполнено |
| Baseline и Improved, общая безопасность | `app/agent.py`, два промпта | Тесты, четыре real eval | 480 прогонов двух версий | [отчёт](../project_passport.md#7-результаты-версий), [экспорты](../eval/mlflow_history.json) | выполнено |
| Версии кода и зависимостей | Git, manifest, pinned requirements | Сверка manifest с Git; чистый клон | Коммиты/хеши исторических запусков сохранены | [экспорт 1–3](../eval/mlflow_history.json), [экспорт 4](../eval/final_evaluation_export.json) | выполнено |
| Версии данных, SQL и документов | Git hashes, RAG manifest | Проверка копий и исторических blob | Оригиналы и копии совпадают; хеши зафиксированы | [версии и хеши](../project_passport.md#4-версии-кода-данных-и-окружения), [целостность SQLite](../project_passport.md#11-артефакты-и-traces) | выполнено |
| Версии модели, промптов, генерации | Eval manifest и MLflow params | Сверка manifest/Git blobs | Исторические параметры не заменены нынешними | [экспорты](../eval/mlflow_history.json) | выполнено |
| Главная метрика и порог | `eval/metrics.py`, рубрика | Тесты gate, graded rows | ≥80% combined Improved, 0 зарегистрированных критических | [rubric.md](../eval/rubric.md), [stage7](../eval/stage7_report.md) | выполнено |
| Сравнение качества | `eval/run_eval.py`, агрегаты | 4 real × 120; повторный расчёт | Последний: 75% Baseline / 95% Improved combined | [экспорт 4](../eval/final_evaluation_export.json) | выполнено |
| Независимая ручная оценка текста | `manual_review.csv` локально | Проверено происхождение оценок | Оценки подготовлены ИИ и одобрены владельцем; независимой разметки нет | [stage7](../eval/stage7_report.md) | частично |
| Анализ ≥2 ошибок | `eval/stage4_report.md` | Сверка сохранённых tool sequences | Разобраны 08, 10, 11 и другие | [анализ](../project_passport.md#8-два-ошибочных-случая) | выполнено |
| MLflow experiment/runs | `app/mlflow_tracking.py`, `app/mlflow_restore.py` | Client API и новый чистый клон | Все 8 real runs восстановлены из Git; новые ID связаны с оригинальными | [экспорты](../eval/restore_provenance.json), [тест](../tests/test_mlflow_restore.py) | выполнено |
| MLflow params/metrics/artifacts/traces | MLflow local store, allowlisted exports | Client API, пересчёт и чистый клон | 8 runs с метриками и безопасными артефактами; 4 технических trace-примера последнего запуска | [экспорт 4](../eval/final_evaluation_export.json), [тест](../tests/test_mlflow_restore.py) | выполнено |
| Model Registry | `app/mlflow_model.py`, `app/mlflow_restore.py` | Client API, загрузка обоих пакетов в mock | v1/v2 READY в чистом клоне, v2 связана с последним measured run | [тест](../tests/test_mlflow_restore.py), [паспорт](../project_passport.md#10-зарегистрированная-версия) | выполнено |
| Pipeline prepare | `pipeline/lifecycle.py` | Tests и Airflow task | Проверки исходников, БД, eval, RAG, manifest | [stage7](../eval/stage7_report.md) | выполнено |
| Pipeline evaluate | `pipeline/lifecycle.py`, общий runner | Scheduler real, replay, mock | Свежие 120 real-прогонов один раз; режимы разделены | [stage7](../eval/stage7_report.md) | выполнено |
| Pipeline validate / Quality Gate | `pipeline/lifecycle.py`, `eval/metrics.py` | Заблокированный, mock и PASS DAG runs | Неполный/неудачный кандидат не выпущен | [stage7](../eval/stage7_report.md) | выполнено |
| Pipeline publish | `pipeline/lifecycle.py` | DAG и mock smoke | Локальная v2 выпущена после PASS, прежний указатель сохранён | [stage7](../eval/stage7_report.md) | выполнено |
| Airflow DAG с четырьмя задачами | `dags/course_support_lifecycle.py` | UI, Scheduler, `dags test` | Успех, блокировка, повтор, retry; DAG загружается | [stage7](../eval/stage7_report.md) | выполнено |
| Повтор без порчи артефактов | `pipeline/lifecycle.py` | Replay C/D | Разные run ID, runs/Registry без дубликатов | [stage7](../eval/stage7_report.md) | выполнено |
| FastAPI `/ask`, `/health`, `/version` | `app/api.py`, `scripts/serve.py` | HTTP mock и чистый клон | Все 3 маршрута HTTP 200 | [README](../README.md) | выполнено |
| Docker и smoke-test | `Dockerfile`, `.dockerignore` | Реальная сборка и запуск | UID 10001, read-only, loopback, 4 маршрута HTTP 200 | [паспорт](../project_passport.md#17-docker) | выполнено |
| Unit/integration/security tests | `tests/` | `pytest -v` локально и в клоне | 103 passed | [CI](https://github.com/daniil-nifanin/course-support-mlops/actions/runs/50311084153) | выполнено |
| GitHub Actions CI | `.github/workflows/ci.yml` | CI коммита `632ff97` | `success`, 103 passed, mock без ключа | [run 50311084153](https://github.com/daniil-nifanin/course-support-mlops/actions/runs/50311084153) | выполнено |
| Monitoring, токены, ресурсы | `app/monitoring.py` | Контролируемые сигналы и historical traces | Технические и quality метрики разделены; CPU/RSS точечные | [паспорт](../project_passport.md#19-мониторинг) | выполнено |
| Feedback и ручной разбор | `app/feedback.py`, `/feedback` | Mock API, review CLI | Оценка связана с trace и сессией | [паспорт](../project_passport.md#19-мониторинг) | выполнено |
| Rollback | `pipeline/rollback.py` | Два перезапуска FastAPI | Improved v2 → Baseline → Improved v2 | [паспорт](../project_passport.md#21-rollback) | выполнено |
| Паспорт, 23 пункта | `project_passport.md` | Сверка §24 | 23 нумерованных пункта, ограничения указаны | [паспорт](../project_passport.md) | выполнено |
| Воспроизводимость активной v2 из Git | `restore-all`, два безопасных экспорта и карта ID | Новый чистый клон, `verify-all`, HTTP mock | Восстановлены 8 runs, v1/v2 и активная Improved; повтор без дубликатов | [README](../README.md#mlflow-и-model-registry), [тест](../tests/test_mlflow_restore.py) | выполнено |
| Реальные скриншоты компонентов | `artifacts/screenshots/poml/` | Визуальная проверка владельцем и сверка списка файлов | Снимки отобраны по критериям дисциплины и приложены к локальному комплекту | [материалы для сдачи](../README.md#материалы-для-сдачи) | выполнено |

## Скриншоты

Файлы передаются отдельно. Снимки GitHub показывают репозиторий на момент съёмки.

| Критерий | Файлы в локальной подборке |
|---|---|
| Оценка, версии и выпуск | `mlflow_metrics.png`, `mlflow_runs.png`, `mlflow_parameters.png`, `mlflow_artifacts.png`, `mlflow_quality_gate.png`, `mlflow_registry.png`, `restore_all_registry.png` |
| Airflow и исполнение pipeline | `airflow_overview.png`, `airflow_dag_graph.png`, `airflow_success.png`, `airflow_blocked.png`, `airflow_retry.png` |
| Мониторинг и rollback | `monitoring_report.png`, `rollback_baseline_version.png`, `rollback_restored_version.png`, `feedback_review.png` |
| RAG и конфигурация | `mlflow_rag_config.png` |
| Проверки CI и репозиторий | `Actions_CI.png`, `last_CI_results.png`, `repository_main.png` |
