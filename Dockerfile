FROM python:3.12-slim

ARG APP_GIT_COMMIT=unknown
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHON_DOTENV_DISABLED=1 \
    APP_GIT_COMMIT=${APP_GIT_COMMIT} \
    API_HOST=0.0.0.0 \
    API_PORT=8000 \
    ACTIVE_VERSION_PATH=/release/active_version.json \
    LLM_MODE=mock \
    SHOP_DB_PATH=/state/shop.db \
    APP_STATE_DB_PATH=/state/app_state.db \
    TRACE_LOG_PATH=/state/traces.jsonl

WORKDIR /app
COPY requirements-api.txt ./
RUN pip install --no-cache-dir -r requirements-api.txt \
    && groupadd --gid 10001 agent \
    && useradd --uid 10001 --gid 10001 --home-dir /app --no-create-home agent

COPY --chown=10001:10001 app/ ./app/
COPY --chown=10001:10001 scripts/init_db.py scripts/serve.py ./scripts/
COPY --chown=10001:10001 data/shop.sql ./data/shop.sql
COPY --chown=10001:10001 docs/rules.md docs/courses.md ./docs/
COPY --chown=10001:10001 prompts/baseline.md prompts/improved.md ./prompts/
RUN mkdir /state /release && chown 10001:10001 /state && chmod 700 /state

USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "scripts.serve"]
