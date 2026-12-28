"""Pipeline steps in one registry, computed per partition and recomputed only when stale.

A partition's fingerprint combines its step's name and version with the digests of what it reads,
so it goes stale when either the logic or the inputs change. A step declares what each partition
reads of each input: some partitions, some rows as known at the partition's Knowledge time, or the
whole dataset; while it computes, it can read nothing else, so a fingerprint always covers the
data its output depends on. Volatile steps read the outside world instead of other datasets: they
are recomputed only when their partition is missing, when their version changes, or when forced.

A step that waits on a language model computes its stale partitions at once, each through its own
guarded view of the context, and every view sends its calls through one pool as large as the
model server's concurrency, so a GPU server's batch stays full whether a partition makes one call
or dozens.
"""

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

import polars as pl

from disprop.checks import Check
from disprop.config import Settings
from disprop.http import HttpClient, HttpError, RateLimit
from disprop.raw import RawStore
from disprop.tables import Rows, Tables

log = logging.getLogger(__name__)


class CallMap(Protocol):
    """Runs a call on each item and returns the results in order, as `Context.map_calls` does."""

    def __call__[T, R](self, call: Callable[[T], R], items: Iterable[T]) -> list[R]: ...


def in_turn[T, R](call: Callable[[T], R], items: Iterable[T]) -> list[R]:
    """A `CallMap` that runs the calls one after another."""
    return [call(item) for item in items]


@dataclass
class _Common:
    """What every view of a run's context shares, whichever partition it computes."""

    # Guards the fields below, never held while a value is built.
    lock: threading.Lock = field(default_factory=threading.Lock)
    # One client, so that each host's rate limit holds across partitions computed at once.
    http: HttpClient | None = None
    values: dict[tuple[str, str], object] = field(default_factory=dict)
    # A lock per value being built, so that partitions wanting it wait for the one build while
    # the build itself may use the context, from other threads too.
    building: dict[tuple[str, str], threading.Lock] = field(default_factory=dict)
    # The value each slot holds, by its key.
    slots: dict[str, tuple[str, str]] = field(default_factory=dict)
    calls: ThreadPoolExecutor | None = None


@dataclass
class Context:
    settings: Settings
    tables: Tables
    raw: RawStore
    rate_limits: Mapping[str, RateLimit] = field(default_factory=dict)
    _common: _Common = field(default_factory=_Common)

    def view(self, tables: Tables) -> "Context":
        """The same context reading through other tables, sharing everything else."""
        return replace(self, tables=tables)

    def shared[T](
        self,
        name: str,
        inputs: Sequence[str],
        build: Callable[[], T],
        *,
        slot: str | None = None,
    ) -> T:
        """A value that many partitions use, such as a lookup built from whole tables.

        It is built once per content of the named datasets, so partitions computed after an input
        changes get a fresh value; partitions computed at once wait for the one build. Values too
        large to keep side by side name a `slot`, which holds only the latest of them.
        """
        key = (name, "|".join(self.tables.digest(dataset) for dataset in inputs))
        common = self._common
        with common.lock:
            if key in common.values:
                return common.values[key]  # type: ignore[return-value]
            building = common.building.setdefault(key, threading.Lock())
        with building:
            with common.lock:
                if key in common.values:
                    return common.values[key]  # type: ignore[return-value]
                if slot is not None:
                    # Freed before the next is built, so that two are never held at once.
                    common.values.pop(common.slots.pop(slot, key), None)
            value = build()
            with common.lock:
                common.values[key] = value
                if slot is not None:
                    common.slots[slot] = key
                del common.building[key]
            return value

    @property
    def http(self) -> HttpClient:
        common = self._common
        with common.lock:
            if common.http is None:
                if not self.settings.sec_user_agent:
                    raise RuntimeError("set DISPROP_SEC_USER_AGENT to 'Name email' in .env")
                common.http = HttpClient(
                    user_agent=self.settings.sec_user_agent,
                    limits=self.rate_limits,
                    schedules=self.settings.rate_limits_dir,
                )
            return common.http

    @http.setter
    def http(self, client: HttpClient) -> None:
        self._common.http = client

    def map_calls[T, R](self, call: Callable[[T], R], items: Iterable[T]) -> list[R]:
        """Each item's language-model call, in order, through the pool every partition shares.

        The pool runs `llm_concurrency` calls at once across all partitions. A failed call
        re-raises only once the others are done, so their answers are cached for the next run.
        A call must not map calls itself, since it would wait on the pool it occupies.
        """
        common = self._common
        with common.lock:
            if common.calls is None:
                common.calls = ThreadPoolExecutor(
                    max_workers=self.settings.llm_concurrency, thread_name_prefix="llm-call"
                )
            pool = common.calls
        futures = [pool.submit(call, item) for item in items]
        wait(futures)
        return [future.result() for future in futures]

    def fetch(self, *, source: str, key: str, url: str, retries: int | None = None) -> bytes | None:
        """Fetch an immutable document once, keeping it in the raw store; None if it does not exist.

        Only use this for documents that never change at their URL, such as filed documents.
        `retries` overrides the HTTP client's retry budget for this request.
        """
        stored = self.raw.latest(source, key)
        if stored is not None:
            return self.raw.read_bytes(stored.sha256)
        if self.raw.is_missing(source, key):
            return None
        try:
            content = self.http.get(url, retries=retries).content
        except HttpError as error:
            if error.status == 404:
                self.raw.record_missing(source=source, key=key, url=url, status=404)
                return None
            raise
        self.raw.put_bytes(source=source, key=key, url=url, content=content)
        return content


# What a partition reads of an input: some partitions, one or more row selections, or, as None,
# the whole dataset.
Read = Sequence[str] | Rows | Sequence[Rows] | None
Reads = Callable[[Context, str], Mapping[str, Read]]


def selections(read: Read) -> tuple[Rows, ...] | None:
    """The row selections of a declared read, or None if it names partitions or the whole."""
    if isinstance(read, Rows):
        return (read,)
    if read and all(isinstance(item, Rows) for item in read):
        return tuple(item for item in read if isinstance(item, Rows))
    return None


def declared_partitions(read: Read) -> list[str] | None:
    """The partitions a declared read names, or None if it reads the whole dataset."""
    if read is None:
        return None
    if isinstance(read, Rows):
        return []
    return [item for item in read if isinstance(item, str)]


def today(_: Context) -> list[str]:
    """The partitions of a step that keeps a daily snapshot of an outside source: today's."""
    return [datetime.now(UTC).date().isoformat()]


def latest_partition(context: Context, dataset: str) -> str:
    """The latest partition of a dataset kept as daily snapshots."""
    snapshots = context.tables.partitions(dataset)
    if not snapshots:
        raise RuntimeError(f"no snapshot yet: run the {dataset} step first")
    return snapshots[-1]


def latest(*datasets: str) -> Reads:
    """The `reads` of a step that uses only the latest snapshot of each of these inputs."""

    def reads(context: Context, _: str) -> Mapping[str, Read]:
        return {dataset: [latest_partition(context, dataset)] for dataset in datasets}

    return reads


@dataclass(frozen=True)
class Step:
    """Produces the dataset of the same name, one partition at a time."""

    name: str
    version: str
    compute: Callable[[Context, str], pl.DataFrame]
    partitions: Callable[[Context], Sequence[str]]
    inputs: tuple[str, ...] = ()
    # What an output partition reads of each input; inputs left out are read whole.
    reads: Reads | None = None
    checks: tuple[Check, ...] = ()
    volatile: bool = False
    # Configuration that changes the output without changing the inputs, such as the language
    # model and prompt version, so that changing it makes the partitions stale.
    parameters: Callable[[Context], Mapping[str, object]] | None = None
    # The same for configuration that differs between partitions, so that changing one leaves the
    # others current.
    partition_parameters: Callable[[str], Mapping[str, object]] | None = None
    # Stale partitions are computed at once, `llm_concurrency` of them: for steps that wait on a
    # language model rather than compute.
    concurrent: bool = False


class Registry:
    def __init__(self, steps: Iterable[Step]) -> None:
        self._steps: dict[str, Step] = {}
        for step in steps:
            if step.name in self._steps:
                raise ValueError(f"step {step.name!r} registered twice")
            self._steps[step.name] = step
        for step in self._steps.values():
            unknown = [name for name in step.inputs if name not in self._steps]
            if unknown:
                raise ValueError(f"step {step.name!r} reads unknown datasets {unknown}")
        self._order = self._topological_order()

    def __getitem__(self, name: str) -> Step:
        if name not in self._steps:
            raise KeyError(f"unknown step {name!r}")
        return self._steps[name]

    def __iter__(self) -> Iterator[Step]:
        return (self._steps[name] for name in self._order)

    def upstream(self, name: str) -> list[Step]:
        """The step and everything it depends on, dependencies first."""
        needed: set[str] = set()
        pending = [name]
        while pending:
            current = pending.pop()
            if current not in needed:
                needed.add(current)
                pending.extend(self[current].inputs)
        return [self._steps[step] for step in self._order if step in needed]

    def _topological_order(self) -> list[str]:
        order: list[str] = []
        state: dict[str, str] = {}

        def visit(name: str) -> None:
            if state.get(name) == "done":
                return
            if state.get(name) == "visiting":
                raise ValueError(f"cycle through step {name!r}")
            state[name] = "visiting"
            for dependency in self._steps[name].inputs:
                visit(dependency)
            state[name] = "done"
            order.append(name)

        for name in self._steps:
            visit(name)
        return order


class CheckFailedError(RuntimeError):
    def __init__(self, step: str, partition: str, failures: list[str]) -> None:
        super().__init__(f"{step}/{partition} failed checks: {'; '.join(failures)}")
        self.failures = failures


class UndeclaredReadError(RuntimeError):
    """A step read data that its partition's fingerprint does not cover."""


class GuardedTables(Tables):
    """The tables as a step sees them while it computes: only what its fingerprint covers.

    The step reads its inputs only, and of each what it declares: of a dataset declared by some of
    its partitions, only those are there to list and read; declared rows are read through `select`;
    a dataset left undeclared is read whole. Rows of every key as known at a moment let the step
    read the dataset whole too, for lookups such as the Resolver that are built once and filter by
    the moment themselves.
    """

    def __init__(self, tables: Tables, step: Step, declared: Mapping[str, Read]) -> None:
        super().__init__(tables.root)
        self._tables = tables
        self._step = step
        self._declared = declared

    def path(self, dataset: str, partition: str) -> Path:
        return self._tables.path(dataset, partition)

    def write(self, dataset: str, partition: str, frame: pl.DataFrame, fingerprint: str) -> None:
        raise UndeclaredReadError(f"{self._step.name} writes {dataset} while it computes")

    def fingerprint(self, dataset: str, partition: str) -> str | None:
        return self._tables.fingerprint(dataset, partition)

    def content(self, dataset: str, partition: str) -> str | None:
        return self._tables.content(dataset, partition)

    def partitions(self, dataset: str) -> list[str]:
        visible = self._visible(dataset)
        present = self._tables.partitions(dataset)
        return present if visible is None else [p for p in present if p in visible]

    def exists(self, dataset: str, partition: str) -> bool:
        self._check(dataset, [partition])
        return self._tables.exists(dataset, partition)

    def digest(self, dataset: str, partitions: Iterable[str] | None = None) -> str:
        listed = self.partitions(dataset) if partitions is None else list(partitions)
        self._check(dataset, listed)
        return self._tables.digest(dataset, listed)

    def read(
        self,
        dataset: str,
        partitions: Iterable[str] | None = None,
        columns: Sequence[str] | None = None,
    ) -> pl.DataFrame:
        listed = self.partitions(dataset) if partitions is None else list(partitions)
        self._check(dataset, listed)
        return self._tables.read(dataset, listed, columns)

    def select(self, dataset: str, rows: Rows) -> pl.DataFrame:
        self._check_rows(dataset, rows)
        return self._tables.select(dataset, rows)

    def view_digest(self, dataset: str, rows: Rows) -> str:
        self._check_rows(dataset, rows)
        return self._tables.view_digest(dataset, rows)

    def glob(self, dataset: str) -> str:
        if self._visible(dataset) is not None:
            raise UndeclaredReadError(f"{self._step.name} reads all of {dataset} by glob")
        return self._tables.glob(dataset)

    def _declaration(self, dataset: str) -> Read:
        if dataset not in self._step.inputs:
            raise UndeclaredReadError(f"{self._step.name} reads {dataset}, not one of its inputs")
        return self._declared.get(dataset)

    def _visible(self, dataset: str) -> set[str] | None:
        """The partitions the step may read whole, or None if it may read all of them."""
        declared = self._declaration(dataset)
        rows = selections(declared)
        if rows is None:
            named = declared_partitions(declared)
            return None if named is None else set(named)
        whole = [selection for selection in rows if not selection.keyed]
        if not whole:
            raise UndeclaredReadError(
                f"{self._step.name} declares rows of {dataset}; it reads them with select"
            )
        if any(selection.partitions is None for selection in whole):
            return None
        return {partition for selection in whole for partition in selection.partitions or ()}

    def _check(self, dataset: str, partitions: Sequence[str]) -> None:
        visible = self._visible(dataset)
        if visible is not None and not set(partitions) <= visible:
            raise UndeclaredReadError(
                f"{self._step.name} reads partitions of {dataset} it does not declare"
            )

    def _check_rows(self, dataset: str, rows: Rows) -> None:
        declared = self._declaration(dataset)
        if declared is None or rows in (selections(declared) or ()):
            return
        raise UndeclaredReadError(
            f"{self._step.name} selects rows of {dataset} it does not declare"
        )


def guarded(context: Context, step: Step, declared: Mapping[str, Read]) -> Context:
    """The context a step computes a partition with: a derived step reads only what it declares."""
    if step.volatile:
        return context
    return context.view(GuardedTables(context.tables, step, declared))


class RunFailedError(RuntimeError):
    """Some partitions of a run failed; the others were written."""

    def __init__(self, step: str, errors: Mapping[str, Exception]) -> None:
        details = "; ".join(f"{partition}: {error}" for partition, error in errors.items())
        super().__init__(f"{step}: {len(errors)} partitions failed: {details}")
        self.errors = dict(errors)


@dataclass(frozen=True)
class RunReport:
    step: str
    computed: list[str]
    skipped: list[str]


@dataclass(frozen=True)
class _Stale:
    """A partition to compute, with the fingerprint it gets and what it declares it reads."""

    partition: str
    fingerprint: str
    declared: Mapping[str, Read]


class Runner:
    def __init__(self, registry: Registry, context: Context) -> None:
        self.registry = registry
        self.context = context

    def declared(self, step: Step, partition: str) -> Mapping[str, Read]:
        """What a partition reads of each input, as its step declares."""
        if step.volatile or step.reads is None:
            return {}
        declared = step.reads(self.context, partition)
        unknown = sorted(set(declared) - set(step.inputs))
        if unknown:
            raise ValueError(f"{step.name} declares reads of {unknown}, which are not its inputs")
        return declared

    def fingerprint(
        self, step: Step, partition: str, declared: Mapping[str, Read] | None = None
    ) -> str:
        payload: dict[str, object] = {
            "step": step.name,
            "version": step.version,
            "partition": partition,
        }
        if not step.volatile:
            reads = self.declared(step, partition) if declared is None else declared
            payload["inputs"] = {name: self._digest(name, reads.get(name)) for name in step.inputs}
        if step.parameters is not None:
            payload["parameters"] = step.parameters(self.context)
        if step.partition_parameters is not None:
            payload["partition_parameters"] = step.partition_parameters(partition)
        encoded = json.dumps(payload, sort_keys=True).encode()
        return hashlib.sha256(encoded).hexdigest()

    def is_stale(self, step: Step, partition: str) -> bool:
        stored = self.context.tables.fingerprint(step.name, partition)
        return stored != self.fingerprint(step, partition)

    def _digest(self, dataset: str, read: Read) -> object:
        rows = selections(read)
        if rows is None:
            return self.context.tables.digest(dataset, declared_partitions(read))
        tables = self.context.tables
        return [
            {"rows": selection.describe(), "digest": tables.view_digest(dataset, selection)}
            for selection in rows
        ]

    def run(
        self, name: str, partitions: Sequence[str] | None = None, *, force: bool = False
    ) -> RunReport:
        step = self.registry[name]
        if partitions is None:
            partitions = step.partitions(self.context)
        skipped: list[str] = []
        errors: dict[str, Exception] = {}
        stale: list[_Stale] = []
        for partition in partitions:
            try:
                declared = self.declared(step, partition)
                fingerprint = self.fingerprint(step, partition, declared)
            except Exception as error:
                log.exception("%s/%s failed", name, partition)
                errors[partition] = error
                continue
            if not force and self.context.tables.fingerprint(name, partition) == fingerprint:
                skipped.append(partition)
            else:
                stale.append(_Stale(partition, fingerprint, declared))
        workers = self.context.settings.llm_concurrency if step.concurrent else 1
        failed = self._compute_all(step, stale, workers)
        errors.update(failed)
        computed = [item.partition for item in stale if item.partition not in failed]
        if errors:
            raise RunFailedError(name, errors)
        return RunReport(name, computed, skipped)

    def _compute_all(
        self, step: Step, stale: Sequence[_Stale], workers: int
    ) -> dict[str, Exception]:
        """Compute the stale partitions, `workers` at once; the errors of those that failed."""
        errors: dict[str, Exception] = {}
        if workers <= 1:
            for item in stale:
                try:
                    self._compute(step, item)
                except Exception as error:
                    log.exception("%s/%s failed", step.name, item.partition)
                    errors[item.partition] = error
            return errors
        queue = iter(stale)
        pending: dict[Future[None], str] = {}
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix=step.name) as pool:

            def submit_next() -> None:
                item = next(queue, None)
                if item is not None:
                    pending[pool.submit(self._compute, step, item)] = item.partition

            # A window of twice the workers keeps them busy without a future for every partition.
            for _ in range(2 * workers):
                submit_next()
            try:
                while pending:
                    done, _ = wait(pending, return_when=FIRST_COMPLETED)
                    for future in done:
                        partition = pending.pop(future)
                        error = future.exception()
                        if isinstance(error, Exception):
                            log.error("%s/%s failed", step.name, partition, exc_info=error)
                            errors[partition] = error
                        elif error is not None:
                            raise error
                        submit_next()
            except BaseException:
                for future in pending:
                    future.cancel()
                raise
        order = {item.partition: number for number, item in enumerate(stale)}
        return dict(sorted(errors.items(), key=lambda entry: order[entry[0]]))

    def _compute(self, step: Step, item: _Stale) -> None:
        started = time.monotonic()
        partition = item.partition
        log.info("computing %s/%s", step.name, partition)
        frame = step.compute(guarded(self.context, step, item.declared), partition)
        failures = [failure for check in step.checks for failure in check(frame)]
        if failures:
            raise CheckFailedError(step.name, partition, failures)
        self.context.tables.write(step.name, partition, frame, item.fingerprint)
        elapsed = time.monotonic() - started
        log.info("wrote %s/%s: %d rows in %.1fs", step.name, partition, frame.height, elapsed)

    def compute(self, name: str, partition: str) -> pl.DataFrame:
        """A partition as its step would write it now, without writing it."""
        step = self.registry[name]
        return step.compute(guarded(self.context, step, self.declared(step, partition)), partition)

    def run_upstream(self, name: str, *, force: bool = False) -> list[RunReport]:
        """Bring a step and its inputs up to date; `force` applies to the step itself only."""
        return [
            self.run(step.name, force=force and step.name == name)
            for step in self.registry.upstream(name)
        ]
