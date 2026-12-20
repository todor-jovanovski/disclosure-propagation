"""Language-model calls through any OpenAI-compatible server, cached as the record (ADR-0017).

A call's cache key covers everything that determines its output: the served model and its weights
revision, the runtime, the task's name and version, the system prompt, the input and the decoding
parameters. Outputs are cached only after they parse against the task's schema, and task-specific
validation such as quote verification runs on the cached output, so it never changes the record.
An output cut off at the task's token budget is never cached: the caller decides how to retry.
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

from disprop.http import HttpClient, HttpError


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
    # Bump whenever the system prompt, the rendering of inputs, the schema or the budget changes.
    version: str
    system: str
    output: type[T]
    # The most tokens a call may generate, reasoning included; the server's context must hold
    # the longest input plus this budget.
    max_tokens: int


class TruncatedOutputError(RuntimeError):
    """The model reached the task's token budget before finishing its output."""


@dataclass(frozen=True)
class Completion:
    """A call's output as the server sent it, with the tokens it read and generated."""

    content: str
    usage: Mapping[str, Any]


class ServerUnavailableError(RuntimeError):
    """An earlier call could not reach the server, so this client sends no more calls."""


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
    """Runs tasks with deterministic decoding, answering repeated calls from the cache.

    Once a call fails to reach the server after its retries, later calls fail at once, so a long
    run whose server went down ends quickly instead of waiting out every call's retries; answers
    already cached are still returned.
    """

    def __init__(self, http: HttpClient, config: ModelConfig, cache: LlmCache) -> None:
        self._http = http
        self._config = config
        self._cache = cache
        self._unreachable: HttpError | None = None

    def run[T: BaseModel](self, task: Task[T], user_message: str) -> T:
        request = self._request(task, user_message)
        key = cache_key(self._config, task, request)
        cached = self._cache.get(key)
        if cached is not None:
            return task.output.model_validate_json(cached)
        completion = self._send(task, request)
        parsed = task.output.model_validate_json(completion.content)
        self._cache.put(key, task, self._config, completion.content, dict(completion.usage))
        return parsed

    def complete(self, task: Task[Any], user_message: str) -> Completion:
        """A call's output straight from the server, neither read from the cache nor kept in it,
        as a check of the server needs."""
        return self._send(task, self._request(task, user_message))

    def _send(self, task: Task[Any], request: Mapping[str, Any]) -> Completion:
        if self._unreachable is not None:
            raise ServerUnavailableError(str(self._unreachable)) from self._unreachable
        url = f"{self._config.base_url.rstrip('/')}/chat/completions"
        try:
            body = self._http.post_json(url, request).json()
        except HttpError as error:
            # Without a status the server never answered: refused, reset or timed out.
            if error.status is None:
                self._unreachable = error
            raise
        choice = body["choices"][0]
        if choice.get("finish_reason") == "length":
            raise TruncatedOutputError(f"{task.name} reached {task.max_tokens} tokens")
        return Completion(choice["message"]["content"], body.get("usage") or {})

    def _request(self, task: Task[Any], user_message: str) -> dict[str, Any]:
        return {
            "model": self._config.model,
            "messages": [
                {"role": "system", "content": task.system},
                {"role": "user", "content": user_message},
            ],
            "temperature": 0,
            "seed": 0,
            "max_tokens": task.max_tokens,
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
