from pathlib import Path

import polars as pl
import pytest

from disprop.config import Settings
from disprop.pipeline import Context, Registry, Runner, Step
from disprop.raw import RawStore
from disprop.registry import build_registry
from disprop.stages import DOCUMENT_STEPS, MODEL_STAGE, StageStoppedError, run_stage
from disprop.tables import Tables


def _runner(tmp_path: Path, *steps: Step) -> Runner:
    settings = Settings(_env_file=None, data_dir=tmp_path)  # type: ignore[call-arg]
    tables = Tables(settings.tables_dir)
    context = Context(settings=settings, tables=tables, raw=RawStore(settings.raw_dir))
    return Runner(Registry(steps), context)


def _flaky(name: str, partitions: int, failures: dict[str, int], inputs: tuple = ()) -> Step:
    def compute(_: Context, partition: str) -> pl.DataFrame:
        if failures.get(partition, 0) > 0:
            failures[partition] -= 1
            raise RuntimeError("no answer")
        return pl.DataFrame({"x": [1]})

    return Step(
        name=name,
        version="1",
        compute=compute,
        partitions=lambda _: [f"p{number}" for number in range(partitions)],
        inputs=inputs,
    )


def test_a_stage_retries_and_goes_on_past_the_odd_failure(tmp_path: Path) -> None:
    runner = _runner(
        tmp_path,
        _flaky("first", 20, {"p3": 1, "p7": 2}),
        _flaky("second", 2, {}, ("first",)),
    )
    said: list[str] = []
    # p3 succeeds the second time; p7 stays missing, and is named.
    assert run_stage(runner, ("first", "second"), said.append) == {"first": ["p7"]}
    assert runner.context.tables.partitions("second") == ["p0", "p1"]
    assert any("p7" in line for line in said)
    # Run again, the stage computes what is missing.
    assert run_stage(runner, ("first", "second"), said.append) == {}


def test_a_stage_stops_when_a_step_fails_widely(tmp_path: Path) -> None:
    broken = {f"p{number}": 9 for number in range(5)}
    runner = _runner(tmp_path, _flaky("first", 20, broken), _flaky("second", 1, {}, ("first",)))
    with pytest.raises(StageStoppedError, match="first: 5 of 20"):
        run_stage(runner, ("first", "second"))
    assert runner.context.tables.partitions("second") == []


def test_the_stages_follow_the_registrys_order() -> None:
    order = {step.name: place for place, step in enumerate(build_registry())}
    registry = build_registry()
    for stage in (DOCUMENT_STEPS, MODEL_STAGE):
        for place, name in enumerate(stage):
            earlier = set(registry[name].inputs) & set(stage)
            assert earlier <= set(stage[:place]), name
            assert name in order
