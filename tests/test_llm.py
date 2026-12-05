from pathlib import Path

import httpx
import orjson
import pytest
from pydantic import BaseModel, ValidationError

from disprop.http import HttpClient
from disprop.llm import LlmCache, LlmClient, ModelConfig, Task


class Answer(BaseModel):
    supplier: str
    quote: str


TASK = Task(name="extract", version="1", system="Extract.", output=Answer)
CONFIG = ModelConfig(
    base_url="http://gpu:8000/v1",
    model="openai/gpt-oss-20b",
    revision="abc123",
    runtime="vllm-0.11",
    extra={"reasoning_effort": "low"},
)


def server(contents: list[str], requests: list[dict]) -> HttpClient:
    replies = iter(contents)

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(orjson.loads(request.content))
        reply = {"choices": [{"message": {"content": next(replies)}}], "usage": {"total": 5}}
        return httpx.Response(200, json=reply)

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
    assert request["reasoning_effort"] == "low"
    assert request["response_format"]["json_schema"]["schema"]["required"] == ["supplier", "quote"]


def test_a_new_task_version_or_weights_revision_misses_the_cache(tmp_path: Path) -> None:
    requests: list[dict] = []
    answer = '{"supplier": "A", "quote": "q"}'
    cache = LlmCache(tmp_path / "cache.sqlite")
    http = server([answer] * 3, requests)
    LlmClient(http, CONFIG, cache).run(TASK, "text")
    LlmClient(http, CONFIG, cache).run(Task("extract", "2", "Extract.", Answer), "text")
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
