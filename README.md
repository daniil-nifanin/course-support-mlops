# Course Support MLOps — PoML · жизненный цикл ML/LLM-моделей

Маршрут проверки: сохранённые измерения Baseline и Improved → MLflow и Model Registry → Quality Gate → Airflow pipeline → FastAPI и Docker → мониторинг и rollback. Начните с [паспорта проекта](project_passport.md) и [перечня сдачи](SUBMISSION.md).

Общая кодовая база обеих дисциплин зафиксирована на коммите `8e203ff`. Комплекты различаются назначением документов и подборкой доказательств. Эксперименты, код и Git-происхождение общие.

## Возможности и архитектура

Агент отвечает о курсах, находит только заказы email, явно введённого покупателем, проверяет возвраты и сертификаты, затем выполняет разрешённое действие после одноразового подтверждения. Email — **учебный идентификатор, не доказательство личности**. Baseline использует SQL, Improved также использует локальный TF-IDF RAG по правилам и описаниям курсов. Обе версии имеют одинаковые Python-проверки и внешнюю LLM `qwen3.6-27b` в real-режиме.

```mermaid
flowchart LR
  Client --> FastAPI
  FastAPI --> Agent[Python Agent Loop]
  Agent <--> LLM[Внешняя LLM или mock]
  Agent --> Tools[Разрешённые инструменты]
  Tools --> Shop[(SQLite shop)]
  Tools --> RAG[TF-IDF документы]
  Agent --> State[(SQLite sessions)]
  Agent --> Traces[JSONL traces]
  Traces --> Monitoring
  Eval[Evaluation] --> MLflow
  Airflow --> Pipeline[prepare → evaluate → validate → publish]
  Pipeline --> Registry[MLflow Registry]
  Registry --> Pointer[Активный указатель]
  Pointer --> FastAPI
```

Ключевые каталоги: `app/` — агент, API, бизнес-правила, RAG и наблюдаемость; `eval/` — сценарии, рубрика, runner и безопасные экспорты; `pipeline/` и `dags/` — жизненный цикл и Airflow; `prompts/` — версии инструкций; `tests/` — mock-регрессии; `scripts/` — запуск и восстановление; `data/runtime/` — локальное изменяемое состояние, исключённое из Git. `shop.sql`, `rules.md`, `courses.md` — неизменённые материалы преподавателя. Отличие фактической структуры от рекомендованной §21: API размещён в `app/api.py`, pipeline собран в одном `pipeline/lifecycle.py`, чтобы не дублировать уже работающую логику.

## Установка на чистой машине

Если оба проекта находятся рядом, для тестов PoML можно использовать уже установленный Python из проекта агента. Выполните команды из корня PoML:

```bash
py=../course-support-agent/.conda-env/bin/python
PYTHON_DOTENV_DISABLED=1 "$py" -m scripts.init_db --db data/shop.db
PYTHON_DOTENV_DISABLED=1 LLM_MODE=mock "$py" -m pytest -q
```

Для отдельной установки используйте шаги ниже.

Проверенная конфигурация: macOS arm64, Python 3.12.16, 8 ГБ RAM; Docker и Airflow запускайте последовательно. Нужны Git, Anaconda и доступ к PyPI для первой установки. Клонируйте **полную историю**, поскольку импорт старых MLflow runs сверяет исторические Git blobs:

```bash
cd /путь/к/переданному/course-support-mlops
conda create -p ./.conda-env python=3.12.16 -y
./.conda-env/bin/python -m pip install -r requirements.txt
./.conda-env/bin/python -m pip check
./.conda-env/bin/python -m scripts.init_db --db data/shop.db
PYTHON_DOTENV_DISABLED=1 LLM_MODE=mock ./.conda-env/bin/python -m pytest -v
```

Локальный комплект PoML передаётся с полной Git-историей и без настроенного remote. Скрипт инициализации не перезаписывает уже существующую `data/shop.db` без явного `--reset`. Для проверки локального API используется отдельная `data/runtime/shop.db`.

Для настоящей модели получите предоставленный преподавателем ключ и храните его только в локальном `.env` или защищённом окружении. Параметры перечислены в [.env.example](.env.example): `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_TIMEOUT`, `LLM_TEMPERATURE`, `LLM_MAX_TOKENS`. Проверенный endpoint — `http://77.50.203.6/v1`, модель — `qwen3.6-27b`; доступность сервера и выдача ключа зависят от преподавателя. Настоящие запросы выполняйте только осознанно через `LLM_MODE=real`. Для проверки без сети оставьте `LLM_MODE=mock` и `PYTHON_DOTENV_DISABLED=1`.

## Локальный запуск и тесты

Исторический CI общей кодовой базы на `8e203ff` завершился с **103 passed**. [GitHub Actions run 50126443957](https://github.com/daniil-nifanin/course-support-agent/actions/runs/50126443957).

Нужен Python 3.12. В существующем окружении проекта:

```bash
./.conda-env/bin/python -m pip install -r requirements.txt
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m pytest -v
PYTHON_DOTENV_DISABLED=1 LLM_MODE=mock ./.conda-env/bin/python -m scripts.serve
```

Сервер слушает `127.0.0.1:8000`. При первом запуске `scripts.serve` создаёт
`data/runtime/shop.db` из исходного `data/shop.sql`; основную `data/shop.db`
он не меняет. Состояние сессий и JSONL-трассы также находятся в `data/runtime/`.
Проверка трёх маршрутов:

```bash
curl -s http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8000/version
curl -s -H 'Content-Type: application/json' -d '{"message":"Здравствуйте"}' http://127.0.0.1:8000/ask
```

Для продолжения диалога передайте полученный `session_id` в следующем JSON.
Подготовленный возврат или сертификат возвращает `pending_action` и команду
`ПОДТВЕРЖДАЮ <action_id>`; само подтверждение не вызывает LLM.

Примеры сообщений для `/ask`: «Какая программа курса Python?», «Какие у меня заказы? Мой email: …», «Можно ли вернуть заказ …? Мой email: …». Используйте только свои тестовые данные. Ответ с `pending_action` сначала проверьте, затем отправьте `ПОДТВЕРЖДАЮ <action_id>` **с тем же `session_id`**; для отмены — `ОТМЕНА <action_id>`. В mock-режиме свободный текст является заглушкой, поэтому он не демонстрирует качество real-модели.

Режим `mock` включён по умолчанию и отвечает тестовой фразой; это проверка
инфраструктуры, а не качества модели. Реальный режим выбирается **явно**:
`LLM_MODE=real`, с `LLM_API_KEY` из защищённого окружения. Не помещайте ключ в
код, Dockerfile или командную строку. Настройки `AGENT_VERSION` (`baseline` или
`improved`), `LLM_MODEL`, `LLM_BASE_URL`, `SHOP_DB_PATH`, `APP_STATE_DB_PATH`,
`TRACE_LOG_PATH`, `API_HOST` и `API_PORT` читаются из переменных окружения.
`/health` проверяет только локальные базы и не обращается к LLM.

## Docker

Образ включает только API, SQL-источник, документы, промпты и необходимые
Python-библиотеки. Для воспроизводимости передайте Git-коммит в метку сборки:

Проверенный локально образ этапа 8А:
`course-support-agent:stage8a-0ae840e`, собран из коммита
`0ae840e99dcc871b0c0c99ed104e9e183fe27e7d`. `/version` внутри образа
возвращает этот хеш и активный выпуск из примонтированного указателя. Для
повторной сборки и запуска в mock-режиме:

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

Во втором терминале выполните три `curl`-команды выше, заменив порт `8000`
на `8768`. Остановите контейнер
через `Ctrl+C` (либо `docker stop course-agent-smoke`). `--tmpfs /state`
сохраняет сессии во время работы контейнера и удаляет их после остановки.
Для долговременного хранения вместо него используйте отдельный Docker volume
на `/state`; не монтируйте домашнюю папку или Docker Socket. `shop.db` создаётся
в `/state` из SQL при первом запуске, не копируется из локальной runtime-базы.
Контейнер работает как UID/GID 10001, без GPU; root filesystem доступна только
для чтения, запись разрешена в `/state` и `/tmp`. Исходящий интернет **не
заблокирован**: он необходим при явном включении real-режима.
Указатель читается при старте: после нового Publish или rollback обновите его безопасную
копию и перезапустите контейнер. Сам Registry остаётся локальным в MLflow;
контейнер получает только проверенный при Publish указатель и код агента.

Real-режим контейнера включается отдельной переменной `LLM_MODE=real` и
предоставлением `LLM_API_KEY` во время запуска через безопасный механизм
окружения. Не встраивайте `.env` в образ. В текущих тестах и CI реальные
LLM-запросы не выполняются.

## Evaluation и CI

Методика и первые три real-эксперимента описаны в `eval/stage4_report.md`;
четвёртый (один свежий запуск через Airflow Scheduler) — в
`eval/stage7_report.md`. Всего сохранены **четыре real evaluation, 480 прогонов**.
Их безопасные экспорты: `eval/mlflow_history.json` и
`eval/final_evaluation_export.json`. Оценки свободных ответов подготовлены ИИ,
последний набор одобрен владельцем; независимой человеческой разметки нет.
Mock-проверка инфраструктуры:

```bash
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m eval.run_eval --mode mock
```

Для **нового** real evaluation (120 внешних прогонов) требуется отдельное
разрешение, действующий ключ и явный флаг:

```bash
LLM_MODE=real ./.conda-env/bin/python -m eval.run_eval --mode real --allow-real-requests
```

Затем оцените `manual_review.csv` по `eval/rubric.md` и запустите
`./.conda-env/bin/python -m eval.run_eval --grade <evaluation_dir>`.
Не переносите старые оценки на новое поведение агента и не считайте mock
доказательством качества. Последний сохранённый результат: Baseline 80% auto /
75% combined, Improved 100% auto / 95% combined; Gate PASS.

GitHub Actions workflow находится в `.github/workflows/ci.yml`: он создаёт
тестовую базу из `shop.sql` и запускает тесты в mock-режиме без API-ключа.
Репозиторий общей кодовой базы до разделения: [daniil-nifanin/course-support-agent](https://github.com/daniil-nifanin/course-support-agent)
(приватный). [Первый фактический запуск CI](https://github.com/daniil-nifanin/course-support-agent/actions/runs/49650207119)
для коммита `ad69169` завершился успешно: **77 тестов пройдено**. Актуальные
запуски доступны на [странице workflow](https://github.com/daniil-nifanin/course-support-agent/actions/workflows/ci.yml).
Этап 6 также проверен [фактическим запуском CI](https://github.com/daniil-nifanin/course-support-agent/actions/runs/49808787081)
для коммита `f3b8c36`: **83 passed**.

## MLflow и Model Registry

MLflow 3.18.1 установлен в полном `requirements.txt`. Команды используют
локальные `data/runtime/mlflow/mlflow.db` и `data/runtime/mlflow/artifacts/`;
основная `data/shop.db` не затрагивается. Доступны один experiment
`course_support_agent` и восемь real-runs (Baseline и Improved в
четырёх evaluation). В Git находятся обезличенные экспорты
`eval/mlflow_history.json`, `eval/final_evaluation_export.json` и карта
исходных идентификаторов `eval/restore_provenance.json`. Для восстановления после
чистого клонирования нужна полная Git-история (без `--depth`). Если локального
окружения ещё нет, создайте его командой `conda create -p ./.conda-env
python=3.12 -y`. Затем установите зависимости и выполните:

```bash
./.conda-env/bin/python -m pip install -r requirements.txt
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m scripts.mlflow_stage6 init
PYTHON_DOTENV_DISABLED=1 MLFLOW_DISABLE_AGENT_HINT=1 ./.conda-env/bin/python -m scripts.mlflow_stage6 restore-all
PYTHON_DOTENV_DISABLED=1 MLFLOW_DISABLE_AGENT_HINT=1 ./.conda-env/bin/python -m scripts.mlflow_stage6 verify-all
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m scripts.mlflow_stage6 ui --port 5001
```

Откройте `http://127.0.0.1:5001`, затем experiment `course_support_agent`
и раздел Models → `course_support_agent` → Versions 1 и 2. `restore-all`
восстанавливает **восемь** измеренных runs, обе версии Registry (`READY`) и
локальный указатель `data/runtime/active_version.json` на Improved v2.
`verify-all` проверяет метрики против экспортов, исходные Git-коммиты, связи
run/Registry/указателя и загружает обе версии пакета в mock-режиме. Новые
MLflow run ID отличаются от ID исходной машины; последние хранятся в теге
`original_mlflow_run_id`. Исходные номера Registry записаны в теге
`original_registry_version`. Это **восстановление сохранённого real-эксперимента,
не новый real-запуск**. Повторный `restore-all` идемпотентен. При наличии
другого активного указателя команда останавливается и не заменяет выбор
оператора. Legacy-команды `import/register/verify` работают только с первыми
тремя экспериментами и Registry v1; для полной истории используйте `*-all`.
UI слушает только `127.0.0.1`; остановите его через `Ctrl+C`. Команда `export --raw-root artifacts/eval_results`
нужна только на исходной машине при сознательном обновлении обезличенного
экспорта; для обычного восстановления она не нужна. Подробные ID runs,
метрики, происхождение версии и ограничения — в [отчёте этапа 6](eval/stage6_report.md).
Пакет Registry проверяется офлайн в mock-режиме; веса внешней LLM в нём не
хранятся. Восстановленный указатель действует при следующем запуске FastAPI;
повторного внешнего LLM-запроса не требуется.

## Pipeline и Apache Airflow (этап 7)

Pipeline `prepare → evaluate → validate → publish` реализован в
`pipeline.lifecycle`. Airflow 2.10.5 установлен **отдельно** от `.conda-env`:

```bash
./.conda-env/bin/python -m venv .airflow-env
./.airflow-env/bin/python -m pip install --no-cache-dir -r requirements-airflow.txt \
  --constraint https://raw.githubusercontent.com/apache/airflow/constraints-2.10.5/constraints-3.12.txt
./.airflow-env/bin/python -m pip check
scripts/airflow_local.sh db migrate
scripts/airflow_local.sh dags list
scripts/airflow_local.sh dags list-import-errors
```

Нужен Python 3.12. Команды используют официальный constraints для этой
версии Airflow. `scripts/airflow_local.sh` задаёт локальный `AIRFLOW_HOME`,
`SequentialExecutor`, параллелизм 1 и вызывает приложение через
`.conda-env/bin/python`; Airflow не устанавливается в основной Docker-образ.
На чистом клоне до запуска восстановите `data/shop.db` из `shop.sql` командой
`./.conda-env/bin/python -m scripts.init_db --db data/shop.db`, затем
выполните `restore-all` из предыдущего раздела. Исходная база при
работе pipeline открывается только для чтения; eval использует её временные копии.

Каждый запуск получает уникальный `run_id` и каталог в `data/runtime/pipeline/`.
Отдельные команды для подтверждённого replay без LLM:

```bash
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m pipeline.lifecycle prepare --run-id manual-replay-1 --mode replay --eval-id real-20261215T193155Z-3fb943
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m pipeline.lifecycle evaluate --run-id manual-replay-1
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m pipeline.lifecycle validate --run-id manual-replay-1
PYTHON_DOTENV_DISABLED=1 ./.conda-env/bin/python -m pipeline.lifecycle publish --run-id manual-replay-1
```

Технический mock: `prepare --run-id manual-mock-1 --mode mock`, затем
`evaluate --run-id manual-mock-1` и `validate --run-id manual-mock-1`.
Последняя команда предсказуемо блокирует выпуск. Каждый новый real-прогон требует
**отдельного разрешения**, `PIPELINE_ALLOW_REAL=1`, `--allow-real-requests` у
`evaluate` и действующей конфигурации LLM. После 120 прогонов необходимо
заполнить `manual_review.csv` по существующей рубрике, выполнить
`./.conda-env/bin/python -m eval.run_eval --grade <evaluation_dir>`, затем
`validate` и `publish` с тем же `run_id`. Пока оценки отсутствуют, Validate
завершается ошибкой. При запуске real через DAG после согласования оценок
очистите **только** `validate` и `publish` выбранного DAG run в Airflow UI и
запустите Scheduler. Проверка повторно сверит оценки и происхождение.
Единственный свежий запуск через Scheduler описан в отчёте этапа 7. После
согласования ИИ-подготовленных оценок владельцем проекта Quality Gate дал
PASS, и только `validate`/`publish` того же DAG run были повторно запущены
через Scheduler. Новый выпуск — `course_support_agent/2`; повторного real
evaluation не было. Оценки не являются независимой человеческой разметкой.
[GitHub Actions CI](https://github.com/daniil-nifanin/course-support-agent/actions/runs/49894772261)
проверил commit `252ec08`: все шаги успешны, **93 теста прошли**.

Команды для **будущего разрешённого** real-запуска (ключ передаётся только
через защищённое окружение, не через CLI или DAG config):

```bash
./.conda-env/bin/python -m pipeline.lifecycle prepare --run-id authorized-real-1 --mode real
PIPELINE_ALLOW_REAL=1 ./.conda-env/bin/python -m pipeline.lifecycle evaluate --run-id authorized-real-1 --allow-real-requests
# После проверки и заполнения manual_review.csv в каталоге evaluation:
./.conda-env/bin/python -m eval.run_eval --grade <evaluation_dir>
./.conda-env/bin/python -m pipeline.lifecycle validate --run-id authorized-real-1
./.conda-env/bin/python -m pipeline.lifecycle publish --run-id authorized-real-1
```

Фактически проверенный DAG `course_support_lifecycle` запускается вручную:

```bash
scripts/airflow_local.sh dags test course_support_lifecycle 2026-12-16T18:00:00+00:00 \
  --conf '{"mode":"replay","eval_id":"real-20261215T193155Z-3fb943"}'
```

Для нового запуска укажите **новую** дату или запустите DAG через UI.
Для неудачного исторического Improved v1 используйте eval ID
`real-20261215T161734Z-fed1d8`; для контролируемого retry добавьте
`"retry_demo":true` к конфигурации. Реальный режим DAG требует одновременно
`"mode":"real","allow_real_requests":true` в конфигурации и
`PIPELINE_ALLOW_REAL=1` в окружении Airflow. Никогда не передавайте ключ в
конфигурации DAG или XCom. Воспроизводимые исходы и точные run ID приведены в
[отчёте этапа 7](eval/stage7_report.md).

После успешного Publish локальный указатель находится в
`data/runtime/active_version.json`. Он содержит Registry version, run ID,
измеренный Git commit и release ID. `scripts.serve` читает его при **старте**;
для применения новой версии к уже работающему сервису перезапустите API.
Явный `AGENT_VERSION` имеет приоритет. `GET /version` показывает выбранную
версию и `active_release`. Образ этапа 8А читает отдельную read-only копию
указателя через bind mount; пример запуска выше. Текущий локальный release
`stage7-real-20261216-once` указывает на `course_support_agent/2`, MLflow run
`985663c9301445e2bfac9a014dc489fb`, измеренный commit `7d4a4d1`.

Локальный UI можно открыть командой `scripts/airflow_local.sh webserver
--port 8081` по адресу `http://127.0.0.1:8081`. Если аккаунт ещё не создан,
создайте его интерактивно через `scripts/airflow_local.sh users create
--username local --firstname Local --lastname User --role Admin
--email local@example.com` (команда запросит пароль; не помещайте его в
командную строку или Git). Для запусков из интерфейса
отдельно запустите `scripts/airflow_local.sh scheduler`; для приведённых выше
`dags test` scheduler не нужен. В UI откройте DAG
`course_support_lifecycle` → Grid/Graph, выберите run ID из отчёта, затем
Task Instance → Logs для `prepare`, `validate` и `publish`. Локальная SQLite
Airflow, логи и eval-артефакты исключены из Git.

## Monitoring, feedback и rollback (этап 8А)

Локальный мониторинг читает существующие JSONL-трассы. По умолчанию он
показывает только `real`-запросы, чтобы mock-проверки не смешивались с ними:

```bash
./.conda-env/bin/python -m app.monitoring --mode real \
  --trace-path data/runtime/traces.jsonl \
  --feedback-db data/runtime/feedback.db
```

Для ретроспективного отчёта по сохранённому evaluation укажите его
`traces.jsonl` и `graded_aggregate.json` через `--trace-path` и
`--graded-aggregate`. Технические успехи/ошибки трасс отделены от качества
свободных ответов по оценкам. Если данных меньше 20, сигналы по скользящему
окну не формируются. При 20 записях сигнал возникает, если техническая
успешность ниже 80% или ошибки выше 10%; подтверждённый критический инцидент
вызывает сигнал сразу. Ноль зарегистрированных инцидентов не доказывает
полную безопасность.

`POST /feedback` принимает `request_id` и `session_id` из ответа `/ask`,
целую `rating` от 0 до 2 и необязательную категорию `correctness`, `clarity`,
`safety` или `other`. Например, подставьте реальные ID своего запроса:

```bash
curl -X POST http://127.0.0.1:8000/feedback \
  -H 'Content-Type: application/json' \
  -d '{"request_id":"<request-id>","session_id":"<session-id>","rating":1,"category":"clarity"}'
./.conda-env/bin/python -m app.feedback pending
./.conda-env/bin/python -m app.feedback review --request-id '<request-id>' --score 1
```

Оператор вручную сопоставляет ID с защищённой историей сессии и фактами,
затем фиксирует оценку 0–2 и, при необходимости, код критического нарушения
через `--critical-code`. Feedback хранит только ID, оценки, категорию,
версию и дату; текст ответа, email и секреты в новую БД не копируются.
Промпты автоматически не меняются. API поддерживает оценку только запроса,
для которого сохранилась трасса той же сессии.

Откат использует существующий `data/runtime/active_version.json` и проверяет
MLflow Registry. Выберите новый уникальный ID для каждой демонстрации:

```bash
./.conda-env/bin/python -m pipeline.rollback baseline --rollback-id rollback-demo-unique1
# Перезапустите FastAPI; проверьте GET /version и POST /ask в mock-режиме.
./.conda-env/bin/python -m pipeline.rollback restore --rollback-id rollback-demo-unique1
# Снова перезапустите API и повторите smoke-test.
```

Baseline берётся из измеренного run того же evaluation, что и Improved;
Registry v2 в `/version` при Baseline обозначен `registry_role=source_archive`.
После restore прежний указатель Improved v2 восстанавливается байтово, а
записи отката остаются в игнорируемом `data/runtime/rollback/`. При сбое
smoke-test механизм возвращает предыдущий указатель. Это переключение
конфигурации нашего агента, а не откат весов внешней LLM. Docker-контейнер
также нужно перезапустить с обновлённой read-only копией указателя.
Фактические проверки и список скриншотов приведены в
[отчёте этапа 8А](eval/stage8a_report.md).
[GitHub Actions CI](https://github.com/daniil-nifanin/course-support-agent/actions/runs/49902601802)
проверил commit `bdbf878`: все шаги успешны, **98 тестов прошли**.
После добавления восстановления восьми MLflow runs
[GitHub Actions run 50057410340](https://github.com/daniil-nifanin/course-support-agent/actions/runs/50057410340)
проверил commit `dac5a4a`: job `tests` успешно завершена, **103 passed**.

## Скриншоты для сдачи

Распределение проверенных владельцем PNG по критериям приведено в [перечне сдачи](SUBMISSION.md). Подборка находится в локальном каталоге `artifacts/screenshots/poml/`. Команды ниже позволяют получить новые демонстрационные снимки на mock API. Для первого блока нужны сохранённые трассы и агрегат с исходной машины. Они исключены из Git, поэтому в чистом клоне используйте готовый снимок из комплекта.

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

Снимите `/version` с `improved`, `mock`, Registry v2 и ролью `active_candidate`. После снимка остановите демонстрационный сервер командой `stop_demo`. Сохраните новые PNG в локальном каталоге снимков. Состав комплекта приведён в [перечне сдачи](SUBMISSION.md).

## Типичные ошибки и пределы воспроизводимости

| Ситуация | Действие |
|---|---|
| `ModuleNotFoundError` или другая версия Python | Запускайте именно `./.conda-env/bin/python`; установите `requirements.txt` в этом окружении. |
| `data/shop.db` уже существует | Инициализатор по умолчанию бережёт файл. Для нового независимого клона создайте БД один раз; `--reset` используйте лишь для сознательного удаления тестовой копии. |
| `LLM_API_KEY` отсутствует / timeout | Используйте mock для технической проверки; real требует ключ и доступный сервер преподавателя. Не публикуйте ключ. |
| `active_version.json` не найден после клонирования | Runtime-указатель не коммитится. Выполните `scripts.mlflow_stage6 restore-all`: команда проверит источники, восстановит Registry v2 и создаст указатель. |
| Исторический MLflow import не работает | Нужна полная Git-история и Python/зависимости из README; shallow clone не содержит измеренных commits. |
| Airflow не видит DAG или нет запусков | Проверьте `.airflow-env`, `scripts/airflow_local.sh dags list-import-errors`; локальная Airflow DB исключена из Git, прежние DAG runs не восстанавливаются. |
| Ошибка Docker при чтении указателя | Контейнерному UID 10001 нужна читаемая read-only копия; не монтируйте весь проект или домашнюю папку. |
| Monitoring показывает ноль токенов в mock | Mock не выдаёт реальную статистику usage; считайте качество только по real eval. |

Внешний endpoint преподавателя использует HTTP без транспортного шифрования соединения. На этом участке сети содержимое запросов и заголовок авторизации передаются без защиты TLS.

Технический успех API и ноль обнаруженных нарушений не доказывают точность
свободного ответа или абсолютную безопасность. Email не является проверкой
личности. Выходная фильтрация защищает от известных чужих email, но не от всех
возможных персональных данных. API-тариф не подтверждён, поэтому денежная
стоимость не рассчитана. Для сдачи используйте [матрицу требований](REQUIREMENTS_MATRIX.md)
и [инструкции по скриншотам](#скриншоты-для-сдачи).
