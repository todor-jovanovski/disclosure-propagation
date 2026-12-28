import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

from disprop import checks
from disprop.config import Settings
from disprop.pipeline import (
    CheckFailedError,
    Context,
    Registry,
    RunFailedError,
    Runner,
    Step,
    UndeclaredReadError,
)
from disprop.raw import RawStore
from disprop.tables import Rows, Tables


def make_context(tmp_path: Path) -> Context:
    return Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )


def counting(frame_for, calls: list[str]):
    def compute(_: Context, partition: str) -> pl.DataFrame:
        calls.append(partition)
        return frame_for(partition)

    return compute


def test_registry_orders_dependencies_first_and_rejects_cycles_and_unknown_inputs() -> None:
    def step(name: str, *inputs: str) -> Step:
        return Step(name, "1", lambda *_: pl.DataFrame(), lambda _: ["p"], inputs=inputs)

    registry = Registry([step("c", "b"), step("b", "a"), step("a"), step("other")])
    assert [s.name for s in registry] == ["a", "b", "c", "other"]
    assert [s.name for s in registry.upstream("c")] == ["a", "b", "c"]
    with pytest.raises(ValueError, match="cycle"):
        Registry([step("a", "b"), step("b", "a")])
    with pytest.raises(ValueError, match="unknown"):
        Registry([step("a", "missing")])


def test_runner_skips_current_partitions_and_recomputes_on_input_change(tmp_path: Path) -> None:
    context = make_context(tmp_path)
    source_calls: list[str] = []
    derived_calls: list[str] = []
    value = {"x": 1}
    source = Step(
        "source",
        "1",
        counting(lambda _: pl.DataFrame({"x": [value["x"]]}), source_calls),
        lambda _: ["all"],
    )
    derived = Step(
        "derived",
        "1",
        counting(
            lambda _: context.tables.read("source").with_columns(y=pl.col("x") * 2), derived_calls
        ),
        lambda _: ["all"],
        inputs=("source",),
    )
    runner = Runner(Registry([source, derived]), context)

    runner.run_upstream("derived")
    runner.run_upstream("derived")
    assert (source_calls, derived_calls) == (["all"], ["all"])

    value["x"] = 5
    runner.run("source", force=True)
    assert runner.is_stale(derived, "all")
    runner.run("derived")
    assert context.tables.read("derived").get_column("y").to_list() == [10]


def test_version_change_makes_partitions_stale(tmp_path: Path) -> None:
    context = make_context(tmp_path)
    v1 = Step("s", "1", lambda *_: pl.DataFrame({"x": [1]}), lambda _: ["p"])
    v2 = Step("s", "2", lambda *_: pl.DataFrame({"x": [2]}), lambda _: ["p"])
    Runner(Registry([v1]), context).run("s")
    report = Runner(Registry([v2]), context).run("s")
    assert report.computed == ["p"]


def test_volatile_steps_are_recomputed_only_when_missing_or_forced(tmp_path: Path) -> None:
    context = make_context(tmp_path)
    calls: list[str] = []
    step = Step(
        "download",
        "1",
        counting(lambda p: pl.DataFrame({"p": [p]}), calls),
        lambda _: ["2026-12-05"],
        volatile=True,
    )
    runner = Runner(Registry([step]), context)
    runner.run("download")
    runner.run("download")
    runner.run("download", force=True)
    runner.run("download", ["2026-12-06"])
    assert calls == ["2026-12-05", "2026-12-05", "2026-12-06"]


def test_failed_partitions_are_not_written_and_do_not_stop_the_others(tmp_path: Path) -> None:
    context = make_context(tmp_path)

    def compute(_: Context, partition: str) -> pl.DataFrame:
        if partition == "broken":
            raise ValueError("source unavailable")
        value = None if partition == "invalid" else 1
        return pl.DataFrame({"x": [value]}, schema={"x": pl.Int64()})

    step = Step(
        "s",
        "1",
        compute,
        lambda _: ["broken", "invalid", "good"],
        checks=(checks.not_null("x"),),
    )
    with pytest.raises(RunFailedError) as failed:
        Runner(Registry([step]), context).run("s")
    assert set(failed.value.errors) == {"broken", "invalid"}
    assert isinstance(failed.value.errors["invalid"], CheckFailedError)
    assert "x: 1 nulls" in str(failed.value)
    assert context.tables.partitions("s") == ["good"]


def test_fetch_keeps_documents_and_remembers_missing_ones(tmp_path: Path) -> None:
    import httpx

    from disprop.http import HttpClient

    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        return httpx.Response(404 if request.url.path == "/gone" else 200, content=b"doc")

    context = make_context(tmp_path)
    context.http = HttpClient(user_agent="t", limits={}, transport=httpx.MockTransport(handler))
    assert context.fetch(source="sec", key="a", url="https://x/a") == b"doc"
    assert context.fetch(source="sec", key="a", url="https://x/a") == b"doc"
    assert context.fetch(source="sec", key="g", url="https://x/gone") is None
    assert context.fetch(source="sec", key="g", url="https://x/gone") is None
    assert requests == ["/a", "/gone"]


def test_changed_parameters_make_partitions_stale(tmp_path: Path) -> None:
    context = make_context(tmp_path)
    model = {"name": "gpt-oss-20b"}
    calls: list[str] = []
    step = Step(
        "extract",
        "1",
        counting(lambda _: pl.DataFrame({"x": [1]}), calls),
        lambda _: ["p"],
        parameters=lambda _: dict(model),
    )
    runner = Runner(Registry([step]), context)

    runner.run("extract")
    runner.run("extract")
    model["name"] = "gemma-3"
    runner.run("extract")

    assert calls == ["p", "p"]


def _moment(year: int) -> datetime:
    return datetime(year, 1, 1, tzinfo=UTC)


def test_partitions_that_read_rows_as_known_then_stay_current_as_later_facts_arrive(
    tmp_path: Path,
) -> None:
    context = make_context(tmp_path)
    first: list[tuple[str, datetime, datetime | None]] = [("a", _moment(2019), _moment(2024))]
    facts = {"rows": first}
    moment = pl.Datetime("us", "UTC")
    schema = {"name": pl.String(), "known_at": moment, "valid_to": moment}
    reference = Step(
        "reference",
        "1",
        lambda *_: pl.DataFrame(facts["rows"], schema=schema, orient="row"),
        lambda _: ["all"],
    )

    def as_of(partition: str) -> Rows:
        return Rows.of(known="known_at", at=_moment(int(partition)), ends=["valid_to"])

    calls: list[str] = []
    derived = Step(
        "derived",
        "1",
        counting(lambda p: context.tables.select("reference", as_of(p)).drop("known_at"), calls),
        lambda _: ["2020", "2022"],
        inputs=("reference",),
        reads=lambda _, partition: {"reference": as_of(partition)},
    )
    runner = Runner(Registry([reference, derived]), context)

    def snapshot() -> list[str]:
        runner.run("reference", force=True)
        return runner.run("derived").computed

    assert snapshot() == ["2020", "2022"]
    # A row known later and an end learnt later change nothing either partition read.
    facts["rows"] = [("a", _moment(2019), _moment(2023)), ("b", _moment(2023), None)]
    assert snapshot() == []
    facts["rows"].append(("c", _moment(2021), None))
    assert snapshot() == ["2022"]
    assert calls == ["2020", "2022", "2022"]
    assert context.tables.read("derived", ["2022"]).get_column("name").to_list() == ["a", "c"]


def test_a_corpus_reuses_what_another_computed_for_the_same_filing(tmp_path: Path) -> None:
    corpora = {"development": ["r1", "r2"], "full": ["r1", "r2", "r3"]}
    reading = {"corpus": "development"}
    texts = {"r2": "same"}
    reports = Step(
        "reports",
        "1",
        lambda _, corpus: pl.DataFrame(
            {"accession": corpora[corpus], "text": [texts.get(a, a) for a in corpora[corpus]]}
        ),
        lambda _: [reading["corpus"]],
    )

    def row(accession: str) -> Rows:
        return Rows.of(partitions=[reading["corpus"]], where={"accession": accession})

    passages = Step(
        "passages",
        "1",
        lambda context, accession: context.tables.select("reports", row(accession)),
        lambda _: corpora[reading["corpus"]],
        inputs=("reports",),
        reads=lambda _, accession: {"reports": row(accession)},
    )
    runner = Runner(Registry([reports, passages]), make_context(tmp_path))
    for step in ("reports", "passages"):
        runner.run(step)
    reading["corpus"], texts["r2"] = "full", "amended"
    runner.run("reports")
    # The filing whose row differs is read again, and the one the first corpus did not hold.
    assert runner.run("passages").computed == ["r2", "r3"]


def test_a_step_reads_only_what_its_partitions_declare(tmp_path: Path) -> None:
    context = make_context(tmp_path)
    for name in ("facts", "other"):
        frame = pl.DataFrame({"key": [1, 2], "known_at": [_moment(2020), _moment(2021)]})
        context.tables.write(name, "all", frame, "x")
    keyed = Rows.of(where={"key": 1}, known="known_at", at=_moment(2022))
    every_key = Rows.of(known="known_at", at=_moment(2022))

    def step(read: object, compute: object) -> Step:
        return Step(
            "s",
            "1",
            lambda c, _: compute(c),  # type: ignore[operator]
            lambda _: ["p"],
            inputs=("facts",),
            reads=lambda *_: {"facts": read},  # type: ignore[dict-item]
        )

    def outcome(read: object, compute: object) -> str:
        source = Step("facts", "1", lambda *_: pl.DataFrame(), lambda _: ["all"])
        other = Step("other", "1", lambda *_: pl.DataFrame(), lambda _: ["all"])
        runner = Runner(Registry([source, other, step(read, compute)]), context)
        try:
            runner.compute("s", "p")
        except UndeclaredReadError as error:
            return str(error)
        return "ok"

    assert outcome(keyed, lambda c: c.tables.select("facts", keyed)) == "ok"
    assert "not one of its inputs" in outcome(None, lambda c: c.tables.read("other"))
    assert "does not declare" in outcome(["p1"], lambda c: c.tables.read("facts", ["all"]))
    assert "with select" in outcome(keyed, lambda c: c.tables.read("facts"))
    assert "with select" in outcome(keyed, lambda c: c.shared("x", ["facts"], lambda: 1))
    assert "does not declare" in outcome(keyed, lambda c: c.tables.select("facts", every_key))
    # Rows of every key as known then may be read whole, by lookups that filter by the moment.
    assert (
        outcome(every_key, lambda c: c.shared("y", ["facts"], lambda: c.tables.read("facts")))
        == "ok"
    )
    assert outcome([keyed, every_key], lambda c: c.tables.select("facts", every_key)) == "ok"
    assert outcome(None, lambda c: c.tables.read("facts")) == "ok"
    assert context.tables.partitions("s") == []


def concurrent_context(tmp_path: Path, calls: int) -> Context:
    return Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent="", llm_concurrency=calls),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )


def test_a_concurrent_step_computes_its_partitions_at_once_each_through_its_own_guard(
    tmp_path: Path,
) -> None:
    context = concurrent_context(tmp_path, 4)
    names = ["a", "b", "c", "d"]
    source = Step("source", "1", lambda _, p: pl.DataFrame({"p": [p]}), lambda _: names)
    # Passes only when all four partitions are computing at the same time.
    together = threading.Barrier(4, timeout=10)

    def compute(view: Context, partition: str) -> pl.DataFrame:
        together.wait()
        return view.tables.read("source", ["a" if partition == "d" else partition])

    derived = Step(
        "derived",
        "1",
        compute,
        lambda _: names,
        inputs=("source",),
        reads=lambda _, partition: {"source": [partition]},
        concurrent=True,
    )
    runner = Runner(Registry([source, derived]), context)
    runner.run("source")

    with pytest.raises(RunFailedError) as failed:
        runner.run("derived")

    # The partition that read another's input failed its own guard; the others were written.
    assert list(failed.value.errors) == ["d"]
    assert isinstance(failed.value.errors["d"], UndeclaredReadError)
    assert context.tables.partitions("derived") == ["a", "b", "c"]
    assert context.tables.read("derived", ["b"]).item() == "b"


def test_every_partitions_model_calls_share_one_pool_of_the_servers_size(tmp_path: Path) -> None:
    context = concurrent_context(tmp_path, 3)
    lock = threading.Lock()
    flight = {"now": 0, "most": 0}

    def call(number: int) -> int:
        with lock:
            flight["now"] += 1
            flight["most"] = max(flight["most"], flight["now"])
        time.sleep(0.02)
        with lock:
            flight["now"] -= 1
        return 2 * number

    step = Step(
        "s",
        "1",
        lambda view, p: pl.DataFrame({"p": p, "result": view.map_calls(call, range(4))}),
        lambda _: ["p1", "p2", "p3", "p4"],
        concurrent=True,
    )
    Runner(Registry([step]), context).run("s")

    assert flight["most"] == 3
    assert context.tables.read("s", ["p2"]).get_column("result").to_list() == [0, 2, 4, 6]


def test_a_failed_model_call_re_raises_once_the_others_are_done(tmp_path: Path) -> None:
    context = concurrent_context(tmp_path, 4)
    finished: list[int] = []

    def call(number: int) -> int:
        if number == 0:
            raise RuntimeError("server error")
        time.sleep(0.02)
        finished.append(number)
        return number

    with pytest.raises(RuntimeError, match="server error"):
        context.map_calls(call, range(4))
    assert sorted(finished) == [1, 2, 3]


def test_partitions_computed_at_once_build_a_shared_value_once(tmp_path: Path) -> None:
    context = concurrent_context(tmp_path, 4)
    builds: list[int] = []

    def build() -> int:
        time.sleep(0.05)
        builds.append(1)
        return 42

    step = Step(
        "s",
        "1",
        lambda view, p: pl.DataFrame({"p": [p], "v": [view.shared("lookup", [], build)]}),
        lambda _: ["p1", "p2", "p3", "p4"],
        concurrent=True,
    )
    Runner(Registry([step]), context).run("s")

    assert builds == [1]
    assert context.tables.read("s").get_column("v").to_list() == [42] * 4


def test_a_slot_holds_only_the_latest_value(tmp_path: Path) -> None:
    context = concurrent_context(tmp_path, 1)
    held: list[int] = []

    def build(value: int) -> int:
        # What was in the slot is gone before the next value is built.
        held.append(sum(name == "rows" for name, _ in context._common.slots.items()))
        return value

    def rows(name: str, value: int) -> int:
        return context.shared(name, [], lambda: build(value), slot="rows")

    assert rows("first", 1) == rows("first", 1) == 1
    assert rows("second", 2) == 2
    # The first is built again, since the second took its place; a value without a slot stays.
    assert context.shared("other", [], lambda: 3) == 3
    assert rows("first", 1) == 1 and context.shared("other", [], lambda: 4) == 3
    assert held == [0, 0, 0]
    assert sorted(name for name, _ in context._common.values) == ["first", "other"]


def test_a_partitions_own_parameters_leave_the_others_current(tmp_path: Path) -> None:
    context = make_context(tmp_path)
    settings = {"a": 1, "b": 1}
    step = Step(
        "s",
        "1",
        lambda _, p: pl.DataFrame({"p": [p]}),
        lambda _: ["a", "b"],
        partition_parameters=lambda partition: {"setting": settings[partition]},
    )
    runner = Runner(Registry([step]), context)
    assert runner.run("s").computed == ["a", "b"]
    settings["b"] = 2
    assert runner.run("s").computed == ["b"]
