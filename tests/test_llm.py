from pathlib import Path

import httpx
import orjson
import pytest
from pydantic import BaseModel, ValidationError

from disprop.http import HttpClient, HttpError
from disprop.llm import (
    LlmCache,
    LlmClient,
    ModelConfig,
    ServerUnavailableError,
    Task,
    TruncatedOutputError,
)


class Answer(BaseModel):
    supplier: str
    quote: str


TASK = Task(name="extract", version="1", system="Extract.", output=Answer, max_tokens=512)
CONFIG = ModelConfig(
    base_url="http://gpu:8000/v1",
    model="openai/gpt-oss-20b",
    revision="abc123",
    runtime="vllm-0.11",
    extra={"reasoning_effort": "low"},
)


def server(
    contents: list[str], requests: list[dict], finish_reasons: list[str] | None = None
) -> HttpClient:
    replies = iter(contents)
    reasons = iter(finish_reasons or ["stop"] * len(contents))

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(orjson.loads(request.content))
        choice = {"message": {"content": next(replies)}, "finish_reason": next(reasons)}
        return httpx.Response(200, json={"choices": [choice], "usage": {"total": 5}})

    return HttpClient(user_agent="t", limits={}, transport=httpx.MockTransport(handler))


def test_requests_are_deterministic_structured_and_cached(tmp_path: Path) -> None:
    requests: list[dict] = []
    answer = '{"supplier": "TSMC", "quote": "we rely on TSMC"}'
    client = LlmClient(server([answer], requests), CONFIG, LlmCache(tmp_path / "cache.sqlite"))

    first = client.run(TASK, "filing text")
    second = client.run(TASK, "filing text")

    assert first == second == Answer(supplier="TSMC", quote="we rely on TSMC")
    [request] = requests
    assert request["temperature"] == 0
    assert request["seed"] == 0
    assert request["max_tokens"] == 512
    assert request["reasoning_effort"] == "low"
    assert request["response_format"]["json_schema"]["schema"]["required"] == ["supplier", "quote"]


def test_a_new_task_version_or_weights_revision_misses_the_cache(tmp_path: Path) -> None:
    requests: list[dict] = []
    answer = '{"supplier": "A", "quote": "q"}'
    cache = LlmCache(tmp_path / "cache.sqlite")
    http = server([answer] * 3, requests)
    LlmClient(http, CONFIG, cache).run(TASK, "text")
    LlmClient(http, CONFIG, cache).run(Task("extract", "2", "Extract.", Answer, 512), "text")
    revised = ModelConfig(CONFIG.base_url, CONFIG.model, "def456", CONFIG.runtime, CONFIG.extra)
    LlmClient(http, revised, cache).run(TASK, "text")
    assert len(requests) == 3


def test_output_that_fails_the_schema_is_not_cached(tmp_path: Path) -> None:
    requests: list[dict] = []
    http = server(['{"supplier": "A"}', '{"supplier": "A", "quote": "q"}'], requests)
    client = LlmClient(http, CONFIG, LlmCache(tmp_path / "cache.sqlite"))
    with pytest.raises(ValidationError):
        client.run(TASK, "text")
    assert client.run(TASK, "text").quote == "q"
    assert len(requests) == 2


def test_once_the_server_is_unreachable_only_cached_calls_are_answered(tmp_path: Path) -> None:
    attempts: list[str] = []
    cache = LlmCache(tmp_path / "cache.sqlite")
    LlmClient(server(['{"supplier": "A", "quote": "q"}'], []), CONFIG, cache).run(TASK, "old")

    def refuse(request: httpx.Request) -> httpx.Response:
        attempts.append(orjson.loads(request.content)["messages"][1]["content"])
        raise httpx.ConnectError("connection refused")

    http = HttpClient(
        user_agent="t",
        limits={},
        transport=httpx.MockTransport(refuse),
        max_retries=1,
        sleep=lambda _: None,
    )
    client = LlmClient(http, CONFIG, cache)
    with pytest.raises(HttpError):
        client.run(TASK, "first")
    with pytest.raises(ServerUnavailableError):
        client.run(TASK, "second")
    assert client.run(TASK, "old").supplier == "A"
    assert attempts == ["first", "first"]


def test_output_cut_off_at_the_budget_raises_and_is_not_cached(tmp_path: Path) -> None:
    requests: list[dict] = []
    answer = '{"supplier": "A", "quote": "q"}'
    http = server(['{"supplier": "A", "quo', answer], requests, ["length", "stop"])
    client = LlmClient(http, CONFIG, LlmCache(tmp_path / "cache.sqlite"))
    with pytest.raises(TruncatedOutputError):
        client.run(TASK, "text")
    assert client.run(TASK, "text").supplier == "A"
    assert len(requests) == 2


def test_a_completion_for_a_check_neither_reads_nor_fills_the_cache(tmp_path: Path) -> None:
    requests: list[dict] = []
    reply = '{"supplier": "TSMC", "quote": "TSMC manufactures"}'
    cache = LlmCache(tmp_path / "cache.sqlite")
    client = LlmClient(server([reply, reply, reply], requests), CONFIG, cache)

    client.run(TASK, "passage")
    completion = client.complete(TASK, "passage")

    assert completion.content == reply and completion.usage == {"total": 5}
    assert len(requests) == 2
    client.run(TASK, "passage")
    assert len(requests) == 2


def test_usage_reports_each_tasks_calls_and_tokens_from_the_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from disprop.cli import app

    monkeypatch.setenv("DISPROP_DATA_DIR", str(tmp_path))
    cache = LlmCache(tmp_path / "llm" / "cache.sqlite")
    usage = {"prompt_tokens": 1_000, "completion_tokens": 200}
    usage_cached = {**usage, "prompt_tokens_details": {"cached_tokens": 500}}
    cache.put("a", TASK, CONFIG, "{}", usage)
    cache.put("b", TASK, CONFIG, "{}", usage_cached)

    result = CliRunner().invoke(app, ["model", "usage"])

    assert result.exit_code == 0, result.output
    row = next(line for line in result.output.splitlines() if line.startswith("extract"))
    assert row.split()[1:6] == ["openai/gpt-oss-20b", "2", "1,000", "200", "25%"]
