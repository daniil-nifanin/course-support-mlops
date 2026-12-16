# Этап 7 — Pipeline и Apache Airflow

Проверено локально 16 декабря 2026 года. Реальных новых запросов к LLM не было.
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
  отдельно только после успешной оценки; этот путь пока не проходил внешний
  end-to-end тест.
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
остановлен; scheduler постоянно не запускался.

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

## Проверки и сохранность

- `./.conda-env/bin/python -m pytest -v`: **92 passed**, 3 предупреждения
  сторонних библиотек. Airflow не требуется для CI-тестов; структура DAG
  проверяется статически, а фактические задачи проверены локально. Удалённый
  GitHub Actions для коммитов этапа 7 ещё не запускался: push не разрешён.
- Основная `data/shop.db`: SHA-256
  `d63278be03ed5465cc5662b791e2dad9181768b375d60dc5cb02a7b3a3df3917`,
  `integrity_check=ok`, foreign-key violations 0. Копии трёх исходных
  материалов преподавателя байтово совпадают с оригиналами.
- Новый real evaluation **не запускался**. Путь real через DAG требует
  отдельного разрешения и ручного завершения оценки; ни показатели replay,
  ни результаты mock не переносятся на новый кандидат. Исходные файлы трёх
  исторических evaluation не менялись. Инфраструктурный DAG текущего
  этапа не был измерен как новая версия агента.

## Оставшиеся ограничения

Локальный указатель применяется при старте FastAPI; уже работающий процесс
нужно перезапустить. Docker-образ этапа 5 был собран до появления указателя
и не пересобирался. Полноценный управляемый rollback и мониторинг относятся
к этапу 8. Реальный новый путь `evaluate → grade → validate → publish` не
выполнен без разрешения на LLM-запросы. Человеческое подтверждение
ИИ-подготовленных оценок остаётся открытым. `dags test` проверяет исполнение
через Airflow, но не заменяет отдельный тест запуска по расписанию; DAG
настроен на ручной запуск.

Для собственных скриншотов: откройте Airflow UI, DAG
`course_support_lifecycle`, Grid или Graph и выберите run ID A/B/C/D из
таблицы. Для B откройте `validate` и `publish`; для D — историю `prepare`
с двумя попытками. Для MLflow откройте experiment `course_support_agent`
и Model Registry → `course_support_agent` → Version 1. Команды запуска UI
приведены в README.
