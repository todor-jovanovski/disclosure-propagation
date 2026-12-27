from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel
from typer.testing import CliRunner

from disprop import model_cli, research_model
from disprop.llm import Completion, Task, TruncatedOutputError
from disprop.statements import ShockStatement, ShockStatements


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
def invoke(monkeypatch: pytest.MonkeyPatch) -> Callable[..., str]:
    """Runs a `disprop model` command against a server, four calls at once."""

    def run(server: object, *arguments: str) -> str:
        context = SimpleNamespace(
            settings=SimpleNamespace(llm_concurrency=4, corpus="development"),
            map_calls=lambda call, items: [call(item) for item in items],
        )
        monkeypatch.setattr("disprop.cli._runner", lambda: SimpleNamespace(context=context))
        monkeypatch.setattr(research_model, "client", lambda *_: server)
        result = CliRunner().invoke(model_cli.app, arguments)
        assert result.exit_code == 0, result.output
        return result.output

    return run


@pytest.fixture
def check(invoke: Callable[..., str], monkeypatch: pytest.MonkeyPatch) -> Callable[..., str]:
    """Runs `disprop model check` on numbered calls."""
    monkeypatch.setattr(
        model_cli, "_calls", lambda _, count: [(TASK, f"call {n}") for n in range(count)]
    )
    return lambda server, *arguments: invoke(server, "check", *arguments)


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


class Reader:
    """Reads one statement a window: a rerun hears another Tone, a reworded prompt another Scope
    too, and a paragraph on its own is cut off."""

    def run(self, task: Task[ShockStatements], message: str) -> ShockStatements:
        if message == "too long":
            raise TruncatedOutputError(message)
        again, reworded = task.version != "1", "perturbed" in task.version
        statement = ShockStatement(
            quote=message,
            channel="demand",
            subject="orders",
            quantity_direction="down",
            tone="positive" if again and message == "orders fell" else "negative",
            scope="market_wide" if reworded else "firm_specific",
            timing="realized",
            magnitude="minor",
            stated_change="",
            control_subtype="not_applicable",
            counterparties=[],
        )
        return ShockStatements(statements=[statement])


def test_stability_tells_the_wording_from_a_rerun(
    invoke: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    texts = ["orders fell", "demand was weak", "too long"]
    windows = [[("release", text)] for text in texts]
    monkeypatch.setattr(
        "disprop.steps.events.event_disclosure_accessions", lambda _: ["0000000001-22-000001"]
    )
    monkeypatch.setattr(
        model_cli, "_statement_windows", lambda *_: (windows, lambda window: window[0][1])
    )

    rows = invoke(Reader(), "stability").splitlines()

    assert rows[0] == "3 windows, of which 1 left out as cut off"
    found = {" ".join(row.split()[:-2]): row.split()[-2:] for row in rows[2:]}
    assert found["in the record too"] == ["100.0%", "100.0%"]
    assert found["same tone"] == ["50.0%", "50.0%"]
    assert found["same scope"] == ["100.0%", "0.0%"]
