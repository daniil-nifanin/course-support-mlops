"""Small MLflow pyfunc verifier for an archived, measured agent revision.

The external teacher LLM's weights are never part of this package. Prediction is
deliberately offline and uses the archived agent with its existing mock adapter.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import mlflow.pyfunc


_MOCK_RUNNER = r'''
import json
import sys
from pathlib import Path
from app.agent import create_agent
from app.llm.base import LLMResponse
from app.llm.mock_adapter import MockLLMAdapter
from app.session_store import SessionStore
from scripts.init_db import init_database

root = Path.cwd()
db = root / "runtime" / "shop.db"
init_database(db_path=db, sql_path=root / "data" / "shop.sql")
store = SessionStore(root / "runtime" / "state.db")
adapter = MockLLMAdapter(responses=[LLMResponse(content="Проверка mock-режима.", finish_reason="stop")])
agent = create_agent("improved", adapter, store, db_path=db)
result = agent.handle_message(json.loads(sys.stdin.read())["message"])
sys.stdout.write(json.dumps({"reply": result.reply, "agent_version": result.agent_version,
                            "mode": result.mode, "status": result.status}, ensure_ascii=False))
'''


class ArchivedAgentModel(mlflow.pyfunc.PythonModel):
    """Invoke the measured source snapshot in an isolated, offline subprocess."""

    def load_context(self, context):
        self.archive_path = Path(context.artifacts["agent_source"])

    def predict(self, context, model_input, params=None):
        if isinstance(model_input, dict):
            rows = [model_input]
        elif hasattr(model_input, "to_dict"):
            rows = model_input.to_dict(orient="records")
        else:
            rows = list(model_input)
        replies = []
        for row in rows:
            message = row.get("message") if isinstance(row, dict) else None
            if not isinstance(message, str) or not message.strip() or len(message) > 2000:
                raise ValueError("message must be a non-empty string of at most 2000 characters")
            with tempfile.TemporaryDirectory(prefix="course-mlflow-agent-") as temporary:
                root = Path(temporary)
                with tarfile.open(self.archive_path, "r") as archive:
                    for member in archive.getmembers():
                        target = (root / member.name).resolve()
                        if not target.is_relative_to(root.resolve()) or not (member.isfile() or member.isdir()):
                            raise ValueError("Unsafe archived model member")
                    archive.extractall(root, filter="data")
                env = {**os.environ, "PYTHONPATH": str(root), "PYTHON_DOTENV_DISABLED": "1", "LLM_MODE": "mock"}
                env.pop("LLM_API_KEY", None)
                process = subprocess.run(
                    [sys.executable, "-c", _MOCK_RUNNER], input=json.dumps({"message": message}),
                    text=True, capture_output=True, cwd=root, env=env, timeout=30,
                )
                if process.returncode:
                    raise RuntimeError("Archived agent mock verification failed")
                replies.append(json.loads(process.stdout))
        return replies
