"""Language-model calls through any OpenAI-compatible server, cached as the record (ADR-0017).

A call's cache key covers everything that determines its output: the served model and its weights
revision, the runtime, the task's name and version, the system prompt, the input and the decoding
parameters. Outputs are cached only after they parse against the task's schema, and task-specific
validation such as quote verification runs on the cached output, so it never changes the record.
"""

import hashlib
import json
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from disprop.http import HttpClient


@dataclass(frozen=True)
class ModelConfig:
    base_url: str
    model: str
    # The weights' identity, such as a Hugging Face commit or a hash of the weight files.
    revision: str
    # The serving software and its version, because kernels change outputs across versions.
    runtime: str
    # Extra request fields the model needs, such as `reasoning_effort` for gpt-oss.
    extra: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Task[T: BaseModel]:
    name: str
    # Bump whenever the system prompt, the rendering of inputs or the schema changes.
    version: str
    system: str
    output: type[T]


class LlmCache:
    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS outputs ("
                " key TEXT PRIMARY KEY, task TEXT NOT NULL, task_version TEXT NOT NULL,"
                " model TEXT NOT NULL, revision TEXT NOT NULL, runtime TEXT NOT NULL,"
                " output TEXT NOT NULL, usage TEXT, created_at TEXT NOT NULL)"
            )

    def get(self, key: str) -> str | None:
        with self._connect() as db:
            row = db.execute("SELECT output FROM outputs WHERE key = ?", (key,)).fetchone()
        return None if row is None else row[0]

    def put(
        self, key: str, task: Task[Any], config: ModelConfig, output: str, usage: object
    ) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO outputs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    key,
                    task.name,
                    task.version,
                    config.model,
                    config.revision,
                    config.runtime,
                    output,
                    json.dumps(usage),
                    datetime.now(UTC).isoformat(),
                ),
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._path)
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            with connection:
                yield connection
        finally:
            connection.close()


class LlmClient:
    """Runs tasks with deterministic decoding, answering repeated calls from the cache."""

    def __init__(self, http: HttpClient, config: ModelConfig, cache: LlmCache) -> None:
        self._http = http
        self._config = config
        self._cache = cache

    def run[T: BaseModel](self, task: Task[T], user_message: str) -> T:
        request = self._request(task, user_message)
        key = cache_key(self._config, task, request)
        cached = self._cache.get(key)
        if cached is not None:
            return task.output.model_validate_json(cached)
        url = f"{self._config.base_url.rstrip('/')}/chat/completions"
        body = self._http.post_json(url, request).json()
        content = body["choices"][0]["message"]["content"]
        parsed = task.output.model_validate_json(content)
        self._cache.put(key, task, self._config, content, body.get("usage"))
        return parsed

    def _request(self, task: Task[Any], user_message: str) -> dict[str, Any]:
        return {
            "model": self._config.model,
            "messages": [
                {"role": "system", "content": task.system},
                {"role": "user", "content": user_message},
            ],
            "temperature": 0,
            "seed": 0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": task.name,
                    "schema": task.output.model_json_schema(),
                    "strict": True,
                },
            },
            **self._config.extra,
        }


def cache_key(config: ModelConfig, task: Task[Any], request: Mapping[str, Any]) -> str:
    identity = {
        "revision": config.revision,
        "runtime": config.runtime,
        "task": task.name,
        "task_version": task.version,
        "request": request,
    }
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
