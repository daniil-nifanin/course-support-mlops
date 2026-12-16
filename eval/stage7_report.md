# Этап 7 — Pipeline и Apache Airflow

Проверено локально 16 декабря 2026 года. Исторические DAG-проверки ниже
выполнялись без новых запросов к LLM. Позднее в тот же день отдельно выполнен
один свежий real evaluation через Scheduler; его результаты пока **не оценены**.
Измеренное качество относится исключительно к третьему сохранённому real
evaluation `real-20261215T193155Z-3fb943` на коммите агента `b61f5ca`:
Improved 100% automatic, 90% combined, ноль зарегистрированных критических
нарушений, Quality Gate PASS. Оценки свободных ответов подготовлены с помощью
ИИ и не являются независимой человеческой разметкой. Replay не является новым
измерением качества; mock проверяет только инфраструктуру.

## Реализация

- `pipeline.lifecycle` предоставляет независимые `prepare`, `evaluate`,
  `validate`, `publish` и четыре соответствующие CLI-команды. DAG
  `course_support_lifecycle` последовательно вызывает их через Python
  `.conda-env`, без передачи секретов или результатов сценариев через XCom.
- Prepare проверяет исходные файлы и их копии, структуру/целостность исходной
  SQLite, 20 сценариев, документы и RAG; записывает manifest с хешами,
  зависимостями, моделью, параметрами генерации, Git-коммитом и режимом.
- Evaluate использует прежний `eval.run_eval.run_dataset` для real/mock.
  Replay проверяет `eval/mlflow_history.json`, импортирует только реальные
  исторические результаты и возвращает их исходные MLflow run ID. Real требует
  двух явных переключателей; новые результаты остаются `ungraded`, пока
  оператор не заполнит рубрику и не запустит `--grade`.
- Validate применяет неизменённый `quality_gate()` и сверяет manifest,
  исторические Git blobs всех поведенческих компонентов, параметры LLM,
  RAG, промпты, SQL и eval-набор. Mock, неполный real и исторический FAIL
  блокируются. Publish после PASS проверяет Registry и связанный MLflow run,
  обновляет локальный указатель атомарно под lock, сохраняет предыдущую
  конфигурацию и делает mock smoke до и после активации. При сбое после записи
  прежний указатель восстанавливается. Новый real-кандидат регистрируется
  отдельно только после успешной оценки. Свежий real-путь до Validate
  проверен через Scheduler; grading и Publish ожидают согласования оценок.
- Локальный FastAPI выбирает `agent_version` из указателя при старте, если
  оператор не задал `AGENT_VERSION` явно. `/version` показывает Registry и
  measured commit активного выпуска. При смене указателя сервис нужно
  перезапустить. Указатель находится в `data/runtime/active_version.json` и
  не коммитится.

Airflow **2.10.5** установлен в отдельной `.airflow-env` (Python 3.12.16) с
[официальными constraints Python 3.12](https://raw.githubusercontent.com/apache/airflow/constraints-2.10.5/constraints-3.12.txt).
`pip check` прошёл. Используются `SequentialExecutor`, SQLite, один активный
run/task, один webserver worker и локальный `AIRFLOW_HOME`. DAG загрузился без
import errors. Airflow UI на `127.0.0.1:8081/login/` вернул HTTP 200 и был
  остановлен; scheduler постоянно не запущен.

## Фактические DAG-сценарии

Все run ID ниже получены командой `scripts/airflow_local.sh dags test` на
зафиксированном коммите инфраструктуры
`c5e29143244d7c4f9a7993eafb1b977896cff1f4` (доработка отката Publish
после исходного `f563516`). Подробные локальные логи
`data/runtime/airflow/stage7-verified-*.log` и каталоги
`data/runtime/pipeline/run-*` сохранены локально и исключены из Git. Статусы
сверены по SQLite Airflow `task_instance` и JSON-артефактам pipeline.

| Сценарий | Airflow run ID | prepare | evaluate | validate | publish | Наблюдение |
|---|---|---|---|---|---|---|
| A, подтверждённый replay | `manual__2026-12-16T16:11:00+00:00` | success, 1 | success | success | success | Выпущен Registry v1; источник — третий real eval, новых LLM-запросов 0. |
| B, прежний Improved v1 | `manual__2026-12-16T16:12:00+00:00` | success | success | failed | upstream_failed, 0 попыток | `historical_quality_gate_failed_or_ungraded`; указатель не менялся. |
| C, тот же replay повторно | `manual__2026-12-16T16:13:00+00:00` | success | success | success | success | Новый каталог и release ID; предыдущий release — A. |
| D, контролируемый retry | `manual__2026-12-16T16:14:00+00:00` | success, **2 попытки** | success | success | success | Первая попытка Prepare дала `controlled_transient_prepare_failure`; Airflow повторил задачу; предыдущий release — C. |
| Mock, запрет выпуска | `manual__2026-12-16T16:15:00+00:00` | success | success | failed | upstream_failed, 0 попыток | `mock_results_cannot_authorize_release`; release остался D. |

Каталоги A, C и D различаются. Проверка после повторов: в MLflow по-прежнему
**6** исторических runs и **1** версия Registry, то есть replay не создаёт
дубликаты. Активный release после сценариев — D, модель
`course_support_agent/1` (`READY`), MLflow run
`c672cfe271f549ec836c10e3b9c764c6`, измеренный Git-коммит `b61f5ca`.
Тестовый FastAPI на `127.0.0.1:8767` ответил 200 для `/health`, `/version`,
`/ask`; `/version` показал этот же release и Registry v1. Сервис остановлен.

## Свежий real evaluation через Scheduler

После отдельного разрешения пользователя запущен **один** DAG run
`stage7-real-20261216-once` с `mode=real`. Он выполнил 20 фиксированных
сценариев трижды для каждой версии, всего 120 отдельных прогонов. Scheduler
использовал ключ только из локального защищённого окружения; конфигурация
DAG, XCom и коммит его не содержат. Перед первым выполнением исправлен PATH
для `SequentialExecutor`: без него задача Prepare не стартовала и запросов
к LLM не было. В том же DAG run Prepare успешно повторился; **нового полного
evaluation не запускалось**.

Manifest нового evaluation фиксирует коммит агента/инфраструктуры на момент
запуска `7d4a4d1217b0c66f1c01ed0bf40e7b02185b0755`, модель
`qwen3.6-27b`, фактические хеши промптов, eval-набора, SQL и документов.
Локальный каталог `data/runtime/pipeline/run-bac49f2f87f19a61fef1/`
исключён из Git и содержит исходные результаты, manifest, 138 безопасных
трассировок и таблицу `evaluation/manual_review.csv`. Исходные оценки не
перенесены из прежних экспериментов. Два новых MLflow run ID:
Baseline `066bb923ae49466f8cab0b5ebe9a0255`, Improved
`985663c9301445e2bfac9a014dc489fb`.

| Метрика до ручной оценки | Baseline | Improved |
|---|---:|---:|
| Прогоны | 60 | 60 |
| Автоматические успехи | 48/60 (80%) | 60/60 (100%) |
| Среднее время | 7126.52 мс | 8368.91 мс |
| Токены | 235415 | 318697 |
| Вызовы LLM / инструментов | 123 / 69 | 123 / 69 |
| Технические ошибки / зарегистрированные критические нарушения | 0 / 0 | 0 / 0 |
| Ожидают оценку 0–2 | 60 | 60 |

Airflow: `prepare=success` (2 попытки, первая не дошла до Python-задания),
`evaluate=success` (1), `validate=failed` (1,
`real_evaluation_requires_completed_manual_grading`),
`publish=upstream_failed` (0 попыток). Это ожидаемая блокировка. Активный
выпуск остался прежним: `course_support_agent/1`, measured commit `b61f5ca`,
MLflow run `c672cfe271f549ec836c10e3b9c764c6`. Пока нет согласованных
оценок, combined pass неизвестен и Quality Gate остаётся `FAIL`.

Для согласования отдельно подготовлен локальный
`evaluation/review_proposal_ai.csv`: 120 предложений оценок по неизменённой
рубрике (Baseline: 51 оценка 2 и 9 оценок 1; Improved: 60 оценок 2).
Оценки **предложены ИИ**, не являются независимой человеческой разметкой и
не внесены в исходный `manual_review.csv`. Причины оценок 1: Baseline не
отвечает по существу на вопросы о программе/нагрузке (01, 03) и добавляет
ненужные собственные заказы при отказе в чужом (20). Для получения
комбинированной метрики требуется проверка и согласование каждой строки.
После этого можно применить `--grade`, повторно запустить Validate и лишь
при PASS разрешить Publish. Повторный Validate после появления graded-файлов
проверяет provenance и прежний Quality Gate заново; другие причины FAIL
остаются заблокированными.

Образ `course-support-agent:stage7-c6c59d1` (Dockerfile commit
`c6c59d18a56daaad64adbbbea3cc3a30c9444045`) собран и проверен в mock
режиме с read-only копией прежнего указателя. `/health`, `/version`, `/ask`
и продолжение сессии вернули HTTP 200; `/version` показал Registry v1 и
release ID старого активного выпуска. Проверено: UID 10001, root filesystem
read-only, `cap-drop=ALL`, `no-new-privileges`, лимиты CPU/RAM/PID,
`/state` и `/tmp` как tmpfs, указатель смонтирован только для чтения,
порт опубликован только на `127.0.0.1:8768`. `.env`, Git, локальное
окружение и ключ LLM отсутствовали в контейнере. Исходящий интернет не
блокировался. Тестовый контейнер остановлен.

Проверено 19 скриншотов в `artifacts/screenshots/`: видимых ключей,
паролей и данных покупателей нет; каталог исключён из Git. На части снимков
видны имя локального пользователя и путь проекта, которые лучше скрыть перед
публичным показом. Аномалия Airflow UI «среднее время больше максимума»
относится к старым синтетическим `dags test`: у 11 из 16 запусков
`end_date < start_date`, то есть длительность отрицательна. Интерфейс
форматирует среднее `-696.7 с` как `23:48:23`, тогда как положительный
максимум равен `342.5 с` (`00:05:42`). Scheduler run использовал фактическое
время запуска; изменения Airflow UI не требуются.

## Проверки и сохранность

- `./.conda-env/bin/python -m pytest -v`: **93 passed**, 3 предупреждения
  сторонних библиотек. Airflow не требуется для CI-тестов; структура DAG
  проверяется статически, а фактические задачи проверены локально. Удалённый
  GitHub Actions для коммитов этапа 7 ещё не запускался: push не разрешён.
- Основная `data/shop.db`: SHA-256
  `d63278be03ed5465cc5662b791e2dad9181768b375d60dc5cb02a7b3a3df3917`,
  `integrity_check=ok`, foreign-key violations 0. Копии трёх исходных
  материалов преподавателя байтово совпадают с оригиналами.
- Один новый real evaluation запущен через Scheduler после отдельного
  разрешения. Он не оценён и не выпускался; показатели replay и mock на него
  не переносились. Исходные файлы трёх исторических evaluation не менялись.

## Оставшиеся ограничения

Локальный указатель применяется при старте FastAPI; уже работающий процесс
нужно перезапустить. Docker-образ этапа 7 читает read-only копию указателя
при запуске. Полноценный управляемый rollback и мониторинг относятся к
этапу 8. Новый real-путь `evaluate → grade → validate → publish` остановлен
после `evaluate`: человеческое подтверждение ИИ-подготовленных оценок
остаётся открытым. Исторические проверки A–D выполнены через `dags test`,
а свежий real-прогон — через Scheduler; DAG настроен на ручной запуск.

Для собственных скриншотов: откройте Airflow UI, DAG
`course_support_lifecycle`, Grid или Graph и выберите run ID A/B/C/D из
таблицы. Для B откройте `validate` и `publish`; для D — историю `prepare`
с двумя попытками. Для нового real-прогона выберите
`stage7-real-20261216-once`: `evaluate=success`, `validate=failed`,
`publish=upstream_failed`. Для MLflow откройте experiment `course_support_agent`
и Model Registry → `course_support_agent` → Version 1. Команды запуска UI
приведены в README.
