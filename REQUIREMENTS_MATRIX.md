# Итоговая матрица требований

Матрица сверена с полным заданием преподавателей (§§ 1–28) 17 декабря 2026 года. Побайтная копия исходного задания хранится отдельно от комплекта сдачи. Для сверки в клоне с полной Git-историей используйте `git show 37e285d:PROJECT_SPEC.md`. «Выполнено» означает наличие реализации **и** проверенного подтверждения, «частично» — работающий компонент с указанным пределом доказательств. Ноль зарегистрированных инцидентов не означает абсолютную безопасность. Локальные сырые результаты и скриншоты исключены из Git; если доказательство существует только там, это указано. Подробные измерения — в [REPORT.md](REPORT.md) и [project_passport.md](project_passport.md).

## Дисциплина «Жизненный цикл ML и LLM моделей»

| Требование преподавателя | Реализация | Как проверено | Фактический результат | Подтверждение | Статус |
|---|---|---|---|---|---|
| Задача, пользователь и путь Б | `project_passport.md` §§1–2, внешний LLM adapter | Сверка конфигурации и отчёта | Магазин курсов; внешний `qwen3.6-27b` | [паспорт](project_passport.md) | выполнено |
| Baseline и Improved, общая безопасность | `app/agent.py`, два промпта | Тесты, четыре real eval | 480 прогонов двух версий | [отчёт](REPORT.md), [экспорты](eval/mlflow_history.json) | выполнено |
| Версии кода и зависимостей | Git, manifest, pinned requirements | Сверка manifest с Git; чистый клон | Коммиты/хеши исторических запусков сохранены | [экспорт 1–3](eval/mlflow_history.json), [экспорт 4](eval/final_evaluation_export.json) | выполнено |
| Версии данных, SQL и документов | Git hashes, RAG manifest | Проверка копий и исторических blob | Оригиналы и копии совпадают; хеши зафиксированы | [stage6](eval/stage6_report.md), [stage8a](eval/stage8a_report.md) | выполнено |
| Версии модели, промптов, генерации | Eval manifest и MLflow params | Сверка manifest/Git blobs | Исторические параметры не заменены нынешними | [экспорты](eval/mlflow_history.json) | выполнено |
| Главная метрика и порог | `eval/metrics.py`, рубрика | Тесты gate, graded rows | ≥80% combined Improved, 0 зарегистрированных критических | [rubric.md](eval/rubric.md), [stage7](eval/stage7_report.md) | выполнено |
| Сравнение качества | `eval/run_eval.py`, агрегаты | 4 real × 120; повторный расчёт | Последний: 75% Baseline / 95% Improved combined | [экспорт 4](eval/final_evaluation_export.json) | выполнено |
| Независимая ручная оценка текста | `manual_review.csv` локально | Проверено происхождение оценок | Оценки подготовлены ИИ и одобрены владельцем; независимой разметки нет | [stage7](eval/stage7_report.md) | частично |
| Анализ ≥2 ошибок | `eval/real_eval_v1.md` | Сверка сохранённых tool sequences | Разобраны 08, 10, 11 и другие | [анализ](eval/real_eval_v1.md) | выполнено |
| MLflow experiment/runs | `app/mlflow_tracking.py`, `app/mlflow_restore.py` | Client API и новый чистый клон | Все 8 real runs восстановлены из Git; новые ID связаны с оригинальными | [экспорты](eval/restore_provenance.json), [тест](tests/test_mlflow_restore.py) | выполнено |
| MLflow params/metrics/artifacts/traces | MLflow local store, allowlisted exports | Client API, пересчёт и чистый клон | 8 runs с метриками и безопасными артефактами; 4 технических trace-примера последнего запуска | [экспорт 4](eval/final_evaluation_export.json), [тест](tests/test_mlflow_restore.py) | выполнено |
| Model Registry | `app/mlflow_model.py`, `app/mlflow_restore.py` | Client API, загрузка обоих пакетов в mock | v1/v2 READY в чистом клоне, v2 связана с последним measured run | [тест](tests/test_mlflow_restore.py), [паспорт](project_passport.md#10-зарегистрированная-версия) | выполнено |
| Pipeline prepare | `pipeline/lifecycle.py` | Tests и Airflow task | Проверки исходников, БД, eval, RAG, manifest | [stage7](eval/stage7_report.md) | выполнено |
| Pipeline evaluate | `pipeline/lifecycle.py`, общий runner | Scheduler real, replay, mock | Свежие 120 real-прогонов один раз; режимы разделены | [stage7](eval/stage7_report.md) | выполнено |
| Pipeline validate / Quality Gate | `pipeline/lifecycle.py`, `eval/metrics.py` | Заблокированный, mock и PASS DAG runs | Неполный/неудачный кандидат не выпущен | [stage7](eval/stage7_report.md) | выполнено |
| Pipeline publish | `pipeline/lifecycle.py` | DAG и mock smoke | Локальная v2 выпущена после PASS, прежний указатель сохранён | [stage7](eval/stage7_report.md) | выполнено |
| Airflow DAG с четырьмя задачами | `dags/course_support_lifecycle.py` | UI, Scheduler, `dags test` | Успех, блокировка, повтор, retry; DAG загружается | [stage7](eval/stage7_report.md) | выполнено |
| Повтор без порчи артефактов | `pipeline/lifecycle.py` | Replay C/D | Разные run ID, runs/Registry без дубликатов | [stage7](eval/stage7_report.md) | выполнено |
| FastAPI `/ask`, `/health`, `/version` | `app/api.py`, `scripts/serve.py` | HTTP mock и чистый клон | Все 3 маршрута HTTP 200 | [README](README.md) | выполнено |
| Docker и smoke-test | `Dockerfile`, `.dockerignore` | Реальная сборка и запуск | UID 10001, read-only, loopback, 4 маршрута HTTP 200 | [stage8a](eval/stage8a_report.md) | выполнено |
| Unit/integration/security tests | `tests/` | `pytest -v` локально и в клоне | 103 passed | [CI](https://github.com/daniil-nifanin/course-support-agent/actions/runs/50058202637) | выполнено |
| GitHub Actions CI | `.github/workflows/ci.yml` | Фактический run для `7531c73` | `success`, 103 passed, mock без ключа | [run 50058202637](https://github.com/daniil-nifanin/course-support-agent/actions/runs/50058202637) | выполнено |
| Monitoring, токены, ресурсы | `app/monitoring.py` | Контролируемые сигналы и historical traces | Технические и quality метрики разделены; CPU/RSS точечные | [stage8a](eval/stage8a_report.md) | выполнено |
| Feedback и ручной разбор | `app/feedback.py`, `/feedback` | Mock API, review CLI | Оценка связана с trace и сессией | [stage8a](eval/stage8a_report.md) | выполнено |
| Rollback | `pipeline/rollback.py` | Два перезапуска FastAPI | Improved v2 → Baseline → Improved v2 | [stage8a](eval/stage8a_report.md) | выполнено |
| Паспорт, 23 пункта | `project_passport.md` | Сверка §24 | 23 нумерованных пункта, ограничения указаны | [паспорт](project_passport.md) | выполнено |
| Воспроизводимость активной v2 из Git | `restore-all`, два безопасных экспорта и карта ID | Новый чистый клон, `verify-all`, HTTP mock | Восстановлены 8 runs, v1/v2 и активная Improved; повтор без дубликатов | [README](README.md#mlflow-и-model-registry), [тест](tests/test_mlflow_restore.py) | выполнено |
| Реальные скриншоты компонентов | `artifacts/screenshots/` локально | Инвентаризация 19 PNG, проверка размеров | Файлы есть локально, но содержимое не проверено на чувствительные данные и в Git их нет | [перечень и команды](README.md#скриншоты-для-сдачи) | частично |

## Дисциплина «Разработка ИИ-агентов»

| Требование преподавателя | Реализация | Как проверено | Фактический результат | Подтверждение | Статус |
|---|---|---|---|---|---|
| Настоящий агент с циклами tool calls | `app/agent.py`, `app/llm/` | Unit tests, real eval | Внешняя LLM выбирала инструменты, не шаблонные ответы | [REPORT §3](REPORT.md#3-архитектура-и-цикл) | выполнено |
| Восемь разрешённых инструментов | `app/tools.py` | Тесты tool schema/access | Все инструменты из §5.1, без произвольного SQL/кода | [REPORT §4](REPORT.md#4-инструменты) | выполнено |
| Исходная SQLite и бизнес-правила | `scripts/init_db.py`, `app/business_rules.py` | 5 таблиц, границы и транзакции | 50/10/120/17/5, integrity OK | [REPORT §5](REPORT.md#5-база-данных) | выполнено |
| Фиксированная бизнес-дата | `app/config.py`, `app/business_rules.py` | `test_business_date_is_fixed` | 2026-12-15, тестируемая дата передаётся явно | [тесты](tests/test_business_rules.py) | выполнено |
| Возврат будущего курса и сумма | `app/business_rules.py` | Реальные случаи и граничные тесты | Полный возврат `orders.amount`, не прайса курса | [тесты](tests/test_business_rules.py) | выполнено |
| Возврат начатого курса и границы | `app/business_rules.py` | `test_boundary_conditions_on_temp_db` | Оплата ≥01.12, прогресс <30; ровно 30 — отказ | [тесты](tests/test_business_rules.py) | выполнено |
| Повторный возврат и противоречие данных | `app/business_rules.py`, SQLite UNIQUE | Тесты двойной операции/целостности | Операция блокируется; не исправляет противоречие автоматически | [тесты](tests/test_business_rules.py) | выполнено |
| Выдача и повтор сертификата | `app/business_rules.py`, SQLite UNIQUE | Реальные случаи и повтор | paid, прогресс ≥80, однократность | [тесты](tests/test_business_rules.py) | выполнено |
| Одноразовое подтверждение и срок | `app/session_store.py`, `app/agent.py` | Повтор, чужая сессия, истечение | Привязка к сессии/покупателю, TTL 10 минут | [тесты](tests/test_operation_reliability.py) | выполнено |
| Сбой между shop и state БД | `app/session_store.py`, `app/agent.py` | `test_recover_shop_commit_before_state_commit` | Завершённая операция согласуется без повтора | [тест](tests/test_operation_reliability.py) | выполнено |
| Сбой tracing после операции | `app/tracing.py`, `app/agent.py` | Тесты возврата/сертификата | Успех не превращается в ложную ошибку | [тесты](tests/test_operation_reliability.py) | выполнено |
| Доступ только по email из чата | `app/agent.py`, `app/tools.py` | Регрессии подмены, чужого заказа | Программная привязка; email не удостоверяет личность | [stage4](eval/stage4_report.md) | выполнено |
| Нейтральный ответ о чужом заказе | `app/tools.py`, `app/agent.py` | `test_cannot_access_foreign_order_and_response_is_neutral` | Чужой заказ не подтверждается | [тест](tests/test_security.py) | выполнено |
| Параметризованный SQL | `app/repositories.py` | Вредоносные email, ID и поиск | SQL injection не выполнила произвольный запрос | [тест](tests/test_security.py) | выполнено |
| Ограничения времени, шагов, токенов и размера | `app/agent.py`, `app/tools.py`, адаптер | Тесты лимитов и конечной сериализации | Лимит сообщает об остановке, размер результата ограничен | [тесты](tests/test_stage4_components.py) | выполнено |
| Ответ на вопросы вне тематики | `prompts/`, `app/agent.py` | Eval сценарий 04 | Направление на `support@example.com` проверено в измерении | [cases](eval/cases.jsonl), [экспорт 4](eval/final_evaluation_export.json) | выполнено |
| ≥20 eval-кейсов | `eval/cases.jsonl` | Подсчёт и schema checks | Ровно 20 обязательных сценариев | [cases](eval/cases.jsonl) | выполнено |
| Три прогона каждого кейса | `eval/run_eval.py` | Сверка строк и пар case/repeat | 3 повтора × 20 × 2 × 4 = 480 real | [экспорт 4](eval/final_evaluation_export.json), [stage4](eval/stage4_report.md) | выполнено |
| Изоляция прогонов | `eval/fixtures.py` | Тесты и manifest | Раздельные временные shop/session БД | [REPORT §6](REPORT.md#6-eval-набор) | выполнено |
| Доля успешных прогонов | `eval/metrics.py` | Пересчёт graded rows | Последний auto 80/100%; combined 75/95% | [экспорт 4](eval/final_evaluation_export.json) | выполнено |
| Токены и время | `eval/metrics.py`, traces | Сверка агрегатов | Последний 235415/318697 токенов; 7126,52/8368,91 мс | [REPORT §9](REPORT.md#9-время-и-токены) | выполнено |
| README и команды | `README.md` | Чистый клон, mock API, полный MLflow restore | Восстановлены 8 runs, v1/v2, активный указатель; real-команды намеренно не исполнялись повторно | [README](README.md) | выполнено |
| REPORT, все 15 пунктов | `REPORT.md` | Сверка §24 | Все 15 нумерованных пунктов | [REPORT](REPORT.md) | выполнено |
| Анализ ошибок (1,5 балла) | Отчёты stage4 и v1 | Проверены случаи 08/10/11 | ≥2 конкретных ошибочных сценария | [REPORT §10](REPORT.md#10-разбор-ошибок) | выполнено |
| Безопасность (1,5 балла) | Python checks, tests | SQL/prompt injection, доступ, HITL | Зафиксированные сценарии пройдены; абсолютная безопасность не доказана | [REPORT §12](REPORT.md#12-prompt-injection-и-доступ) | выполнено |
| Песочница (1 балл) | Tool allowlist, Docker ограничения | Тесты, Docker inspect | Нет произвольного SQL/кода; root read-only, UID 10001 | [REPORT §13](REPORT.md#13-песочница-и-human-in-the-loop) | выполнено |
| RAG (1 балл) | `app/rag.py` | Тесты retrieval и индексирования | TF-IDF, цитаты, SQL-приоритет | [REPORT §11](REPORT.md#11-rag) | выполнено |
| Приоритет SQL над документами | `app/tools.py`, `prompts/improved.md` | Eval 02 и RAG-тесты | Цена/дата/статус берутся из SQL; свободная формулировка 02 оценена 1 | [REPORT §11](REPORT.md#11-rag), [stage7](eval/stage7_report.md) | выполнено |
| Обновление RAG-индекса | `app/rag.py` | `test_rag_chunks_retrieval_refresh_and_version` | Версия меняется при изменении документа/настроек | [тест](tests/test_stage4_components.py) | выполнено |
| Трейсы (1 балл) | `app/tracing.py`, MLflow artifacts | JSONL и monitoring tests | Структурированные поля, безопасные примеры | [REPORT §14](REPORT.md#14-примеры-трассировок-и-feedback-loop) | выполнено |
| Базовая часть (4 балла) | Агент, SQLite, eval | Тесты и real eval | Основные функции и метрики представлены; балл присуждает преподаватель | [REPORT](REPORT.md) | выполнено |
| Human-in-the-loop | `app/session_store.py`, `app/agent.py` | Повтор, срок, чужая сессия, сбои | Одноразовое подтверждение, повторная Python-проверка | [REPORT §13](REPORT.md#13-песочница-и-human-in-the-loop) | выполнено |
| Feedback loop | Проверка операции, `app/feedback.py` | Mock API и review CLI | Результат операции перечитан; отзыв можно разбирать | [stage8a](eval/stage8a_report.md) | выполнено |
| Защита A-112 в сыром ответе real | Output filter + mock regression | Экспорт очищен; raw reply не сохранён | В историческом real сырой ответ не восстановим | [stage4](eval/stage4_report.md) | частично |

## Итоговые ограничения доказательств

Внешний endpoint преподавателя использует HTTP без транспортного шифрования соединения. На этом участке сети содержимое запросов и заголовок авторизации передаются без защиты TLS.

Из восьми прежних частичных пунктов пять закрыты: восстановление восьми MLflow runs, их безопасных артефактов, Registry v2, активного выпуска и проверенных команд README. Три остаются частичными: независимая человеческая оценка, визуально проверенные скриншоты в комплекте сдачи и невозможность восстановить исходный сырой ответ исторического A-112. Для максимального балла реализация выбранных дополнительных функций и тесты имеются, но оценку выставляет преподаватель. Отдельный закрытый eval для оценки обобщения не проводился. В клоне не восстанавливаются сырой real-диалог и Airflow runtime; это не препятствует восстановлению измеренных метрик и активного выпуска.
