# Course Support MLOps

Сервис поддержки покупателей онлайн-курсов с воспроизводимой оценкой Baseline и Improved. Сохранённые измерения сверяются с Git, восстанавливаются в MLflow и используются для проверки и выпуска версии агента.

[Паспорт проекта](project_passport.md)

## Архитектура и структура

`Eval → MLflow → Quality Gate → Registry → FastAPI`. Airflow запускает последовательность Prepare → Evaluate → Validate → Publish. Мониторинг читает обезличенные JSONL-трассы, а rollback переключает указатель версии.

| Каталог | Назначение |
|---|---|
| `app/`, `prompts/` | Agent Loop, FastAPI, инструменты, правила доступа, промпты Baseline и Improved |
| `data/`, `docs/` | SQL для SQLite, правила и документы для RAG |
| `eval/` | 20 сценариев, рубрика, оценка и обезличенные измерения |
| `pipeline/`, `dags/` | Выпуск, rollback и оркестрация Airflow |
| `scripts/`, `tests/`, `.github/workflows/` | Инициализация, запуск, проверки и CI |

## Установка и тесты

Из корня репозитория с полной Git-историей. Нужен Python 3.12. Проект проверен на macOS arm64 с 8 ГБ RAM. Docker и Airflow нужны для соответствующих демонстраций, локальная LLM и GPU не требуются.

```bash
conda create -p ./.conda-env python=3.12.16 -y
./.conda-env/bin/python -m pip install -r requirements.txt
./.conda-env/bin/python -m scripts.init_db --db data/shop.db
export PYTHON_DOTENV_DISABLED=1 LLM_MODE=mock
./.conda-env/bin/python -m pytest -q
```

Если окружение и база уже есть, пропустите их создание. Тесты и CI работают с mock и временными копиями SQLite. В CI коммита `97caf01` прошли 103 теста. [GitHub Actions](https://github.com/daniil-nifanin/course-support-mlops/actions/runs/50344241416).

## API и примеры

```bash
PYTHON_DOTENV_DISABLED=1 LLM_MODE=mock ./.conda-env/bin/python -m scripts.serve
```

В другом терминале:

```bash
curl -s http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8000/version
curl -s -H 'Content-Type: application/json' -d '{"message":"Здравствуйте"}' http://127.0.0.1:8000/ask
```

Примеры запросов к агенту: «Что входит в курс Python?», «Покажи мои заказы» и «Проверь возможность возврата». Для повторных запросов передавайте `session_id`. Бизнес-операция требует команды `ПОДТВЕРЖДАЮ <action_id>` в той же сессии и под тем же покупателем. Подтверждение истекает через 10 минут. Email используется как учебный идентификатор доступа.

Mock подходит для проверки API и не измеряет качество модели. Для реальной работы используются `LLM_MODE=real`, OpenAI-совместимый endpoint и `qwen3.6-27b`. Настройки перечислены в [.env.example](.env.example). Передавайте ключ через защищённое локальное окружение. Предоставленный endpoint использует HTTP без TLS на транспортном участке.

## Evaluation

```bash
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m eval.run_eval --mode mock
```

Четыре реальных измерения дают 480 прогонов. В последнем Baseline получил 80% Auto и 75% Combined, Improved — 100% Auto и 95% Combined. Критических нарушений зарегистрировано 0, Gate — PASS. Оценки текста подготовлены ИИ и согласованы владельцем. Независимой человеческой разметки нет. Mock не годится для выпуска. Настройки, манифесты и результаты доступны в [экспортах](eval/mlflow_history.json) и [данных четвёртого запуска](eval/final_evaluation_export.json). [Рубрика](eval/rubric.md).

Для нового реального измерения требуется явный флаг `--allow-real-requests` при `--mode real` и настроенный API. После заполнения `manual_review.csv` примените `python -m eval.run_eval --grade ПУТЬ_К_КАТАЛОГУ`.

## MLflow и Model Registry

```bash
PYTHON_DOTENV_DISABLED=1 MLFLOW_DISABLE_AGENT_HINT=1 ./.conda-env/bin/python -m scripts.mlflow_stage6 restore-all
PYTHON_DOTENV_DISABLED=1 MLFLOW_DISABLE_AGENT_HINT=1 ./.conda-env/bin/python -m scripts.mlflow_stage6 verify-all
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m scripts.mlflow_stage6 ui --port 5001
```

UI доступен на `127.0.0.1:5001`. Из экспортов восстанавливаются восемь запусков, Registry v1/v2 и активный указатель Improved v2. Новые run ID связаны с исходными тегом `original_mlflow_run_id`. Для проверки Git-хешей нужен клон без `--depth`.

## Airflow и pipeline

```bash
./.conda-env/bin/python -m venv .airflow-env
./.airflow-env/bin/python -m pip install --no-cache-dir -r requirements-airflow.txt \
  --constraint https://raw.githubusercontent.com/apache/airflow/constraints-2.10.5/constraints-3.12.txt
./.airflow-env/bin/python -m pip check
scripts/airflow_local.sh db migrate
scripts/airflow_local.sh dags list
scripts/airflow_local.sh dags list-import-errors
```

Перед запуском создайте локальную SQLite и восстановите MLflow. Используйте новую дату для каждого теста DAG.

```bash
scripts/airflow_local.sh dags test course_support_lifecycle 2026-12-16T18:00:00+00:00 \
  --conf '{"mode":"replay","eval_id":"real-20261215T193155Z-3fb943"}'
```

По отдельности тот же replay выполняется командами:

```bash
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m pipeline.lifecycle prepare --run-id manual-replay-1 --mode replay --eval-id real-20261215T193155Z-3fb943
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m pipeline.lifecycle evaluate --run-id manual-replay-1
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m pipeline.lifecycle validate --run-id manual-replay-1
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m pipeline.lifecycle publish --run-id manual-replay-1
```

Для наблюдения запустите `scripts/airflow_local.sh webserver --port 8081` и отдельно `scripts/airflow_local.sh scheduler`. Для проверки загрузки DAG выполните `scripts/airflow_local.sh dags list-import-errors`. [Наблюдавшиеся статусы и выпуск](eval/stage7_report.md).

## Docker

Выполните после восстановления активного указателя:

```bash
build_commit="$(git rev-parse HEAD)"
image="course-support-mlops:$(git rev-parse --short "$build_commit")"
git archive "$build_commit" | docker build --build-arg "APP_GIT_COMMIT=$build_commit" -t "$image" -
# Указатель выпуска содержит метаданные без секретов. Контейнерному UID
# нужен доступ на чтение; не монтируйте весь каталог проекта.
cp data/runtime/active_version.json data/runtime/docker-active-version.json
chmod 644 data/runtime/docker-active-version.json
docker run --name course-agent-smoke --rm \
  --publish 127.0.0.1:8768:8000 \
  --read-only --cap-drop=ALL --security-opt=no-new-privileges \
  --pids-limit=128 --memory=1g --cpus=2 \
  --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  --tmpfs /state:rw,noexec,nosuid,size=64m,uid=10001,gid=10001 \
  --mount type=bind,src="$(pwd)/data/runtime/docker-active-version.json",dst=/release/active_version.json,readonly \
  --env LLM_MODE=mock "$image"
```

Проверьте те же маршруты на порту 8768. Контейнер работает от UID 10001, с read-only root и локальным портом. Исходящая сеть доступна. По завершении остановите контейнер.

## Логи, feedback и rollback

Сервис пишет JSONL-трассы в `data/runtime/traces.jsonl`. После mock-запроса сводку можно получить командой `python -m app.monitoring --mode mock --trace-path data/runtime/traces.jsonl`. Метрики технической обработки отделены от качества текста. `POST /feedback` связывает оценку с запросом и сессией. Очередь отзывов доступна через `python -m app.feedback pending`, ручная проверка — через `python -m app.feedback review`.

```bash
./.conda-env/bin/python -m pipeline.rollback baseline --rollback-id rollback-demo-unique1
# Перезапустите FastAPI; проверьте GET /version и POST /ask в mock-режиме.
./.conda-env/bin/python -m pipeline.rollback restore --rollback-id rollback-demo-unique1
# Снова перезапустите API и повторите smoke-test.
```

Перезапускайте API после каждого переключения и проверяйте `/version` и `/ask` в mock. Откат меняет активную конфигурацию сервиса. Веса внешней модели находятся у провайдера.

## Типичные ошибки и ограничения

| Ситуация | Действие |
|---|---|
| SQLite отсутствует в чистом клоне | Запустите `scripts.init_db` по инструкции установки |
| MLflow не находит исторический коммит | Используйте полную Git-историю |
| `/version` показывает предыдущий выпуск | Перезапустите API и проверьте `AGENT_VERSION` и путь указателя |
| Airflow не видит DAG | Проверьте отдельное окружение и вывод `dags list-import-errors` |
| Реальный API недоступен | Локально используйте mock, для измерений — сохранённые экспорты |

Промпт улучшался с учётом измеренных кейсов. Оценки не подтверждают обобщение на отдельно закрытом наборе. Полные сырые ответы и Airflow runtime в Git отсутствуют. HTTP-соединение с внешним endpoint не имеет защиты TLS.

## Материалы для сдачи

Передайте [паспорт проекта](project_passport.md) и репозиторий с исходниками, SQL, промптами, [данными evaluation](eval/final_evaluation_export.json) и [картой происхождения](eval/restore_provenance.json). Подборку из 20 PNG передайте отдельно из локального каталога `artifacts/screenshots/poml/`. Снимки GitHub показывают состояние репозитория на момент съёмки.

| Критерий | Файлы в локальной подборке |
|---|---|
| Оценка, версии и выпуск | `mlflow_metrics.png`, `mlflow_runs.png`, `mlflow_parameters.png`, `mlflow_artifacts.png`, `mlflow_quality_gate.png`, `mlflow_registry.png`, `restore_all_registry.png` |
| Airflow и исполнение pipeline | `airflow_overview.png`, `airflow_dag_graph.png`, `airflow_success.png`, `airflow_blocked.png`, `airflow_retry.png` |
| Мониторинг и rollback | `monitoring_report.png`, `rollback_baseline_version.png`, `rollback_restored_version.png`, `feedback_review.png` |
| RAG и конфигурация | `mlflow_rag_config.png` |
| Проверки CI и репозиторий | `Actions_CI.png`, `last_CI_results.png`, `repository_main.png` |
