from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel
from typer.testing import CliRunner

from disprop import model_cli, research_model
from disprop.llm import Completion, Task


class Answer(BaseModel):
    supplier: str


TASK = Task(name="extract", version="1", system="Extract.", output=Answer, max_tokens=512)


class Server:
    """Answers with the message itself, but for one it answers differently each time and one it
    cuts off."""

    def __init__(self, unstable: str = "", cut_off: str = "") -> None:
        self.received: list[str] = []
        self._unstable = unstable
        self._cut_off = cut_off

    def complete(self, _: Task[Any], message: str) -> Completion:
        self.received.append(message)
        content = f"{message} {len(self.received)}" if message == self._unstable else message
        usage = {
            "prompt_tokens": 100,
            "completion_tokens": 10,
            "prompt_tokens_details": {"cached_tokens": 25},
        }
        return Completion(content, usage, cut_off=message == self._cut_off)


@pytest.fixture
def check(monkeypatch: pytest.MonkeyPatch):
    """Runs `disprop model check` against a server, with numbered calls and four at once."""

    def run(server: Server, *arguments: str) -> str:
        context = SimpleNamespace(settings=SimpleNamespace(llm_concurrency=4, corpus="development"))
        monkeypatch.setattr("disprop.cli._runner", lambda: SimpleNamespace(context=context))
        monkeypatch.setattr(research_model, "client", lambda *_: server)
        monkeypatch.setattr(
            model_cli, "_calls", lambda _, count: [(TASK, f"call {n}") for n in range(count)]
        )
        result = CliRunner().invoke(model_cli.app, ["check", *arguments])
        assert result.exit_code == 0, result.output
        return result.output

    return run


def test_the_pace_is_measured_on_calls_the_server_has_not_seen(check) -> None:
    server = Server()

    output = check(server, "--calls", "3", "--load", "20")

    compared, load = server.received[:9], server.received[9:]
    assert set(compared) == {"call 0", "call 1", "call 2"}
    assert sorted(load) == sorted(f"call {n}" for n in range(3, 23))
    assert "same output alone and batched: 3 of 3" in output
    assert "4 at once:" in output
    assert "(25% from the prefix cache)" in output


def test_a_call_answered_differently_in_a_batch_is_counted(check) -> None:
    output = check(Server(unstable="call 1"), "--calls", "3", "--load", "0")

    assert "same output alone and batched: 2 of 3" in output
    assert "same output in two batches of different order: 2 of 3" in output
    assert "at once:" not in output


def test_a_call_cut_off_at_its_budget_does_not_stop_the_check(check) -> None:
    output = check(Server(cut_off="call 5"), "--calls", "3", "--load", "20")

    assert "cut off at the token budget: 1 of 20" in output
