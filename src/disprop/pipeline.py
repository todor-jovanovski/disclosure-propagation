"""Pipeline steps in one registry, computed per partition and recomputed only when stale.

A partition's fingerprint combines its step's name and version with the digests of the input
partitions it reads, so it goes stale when either the logic or the inputs change. Volatile steps
read the outside world instead of other datasets: they are recomputed only when their partition is
missing, when their version changes, or when forced.
"""

import hashlib
import json
import logging
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

import polars as pl

from disprop.checks import Check
from disprop.config import Settings
from disprop.http import HttpClient, HttpError, RateLimit
from disprop.raw import RawStore
from disprop.tables import Tables

log = logging.getLogger(__name__)


@dataclass
class Context:
    settings: Settings
    tables: Tables
    raw: RawStore
    rate_limits: Mapping[str, RateLimit] = field(default_factory=dict)
    _http: HttpClient | None = None
    _shared: dict[tuple[str, str], object] = field(default_factory=dict)

    def shared[T](self, name: str, inputs: Sequence[str], build: Callable[[], T]) -> T:
        """A value that many partitions use, such as a lookup built from whole tables.

        It is built once per content of the named datasets, so partitions computed after an input
        changes get a fresh value.
        """
        key = (name, "|".join(self.tables.digest(dataset) for dataset in inputs))
        if key not in self._shared:
            self._shared[key] = build()
        return self._shared[key]  # type: ignore[return-value]

    @property
    def http(self) -> HttpClient:
        if self._http is None:
            if not self.settings.sec_user_agent:
                raise RuntimeError("set DISPROP_SEC_USER_AGENT to 'Name email' in .env")
            self._http = HttpClient(
                user_agent=self.settings.sec_user_agent, limits=self.rate_limits
            )
        return self._http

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


Reads = Callable[[Context, str], Mapping[str, Sequence[str] | None]]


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

    def reads(context: Context, _: str) -> Mapping[str, Sequence[str] | None]:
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
    # Which input partitions an output partition reads; inputs left out are read whole.
    reads: Reads | None = None
    checks: tuple[Check, ...] = ()
    volatile: bool = False
    # Configuration that changes the output without changing the inputs, such as the language
    # model and prompt version, so that changing it makes the partitions stale.
    parameters: Callable[[Context], Mapping[str, object]] | None = None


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


class Runner:
    def __init__(self, registry: Registry, context: Context) -> None:
        self.registry = registry
        self.context = context

    def fingerprint(self, step: Step, partition: str) -> str:
        payload: dict[str, object] = {
            "step": step.name,
            "version": step.version,
            "partition": partition,
        }
        if not step.volatile:
            reads = step.reads(self.context, partition) if step.reads else {}
            payload["inputs"] = {
                name: self.context.tables.digest(name, reads.get(name)) for name in step.inputs
            }
        if step.parameters is not None:
            payload["parameters"] = step.parameters(self.context)
        encoded = json.dumps(payload, sort_keys=True).encode()
        return hashlib.sha256(encoded).hexdigest()

    def is_stale(self, step: Step, partition: str) -> bool:
        stored = self.context.tables.fingerprint(step.name, partition)
        return stored != self.fingerprint(step, partition)

    def run(
        self, name: str, partitions: Sequence[str] | None = None, *, force: bool = False
    ) -> RunReport:
        step = self.registry[name]
        if partitions is None:
            partitions = step.partitions(self.context)
        selected = list(partitions)
        computed: list[str] = []
        skipped: list[str] = []
        errors: dict[str, Exception] = {}
        for partition in selected:
            fingerprint = self.fingerprint(step, partition)
            if not force and self.context.tables.fingerprint(name, partition) == fingerprint:
                skipped.append(partition)
                continue
            try:
                self._compute(step, partition, fingerprint)
            except Exception as error:
                log.exception("%s/%s failed", name, partition)
                errors[partition] = error
                continue
            computed.append(partition)
        if errors:
            raise RunFailedError(name, errors)
        return RunReport(name, computed, skipped)

    def _compute(self, step: Step, partition: str, fingerprint: str) -> None:
        started = time.monotonic()
        log.info("computing %s/%s", step.name, partition)
        frame = step.compute(self.context, partition)
        failures = [failure for check in step.checks for failure in check(frame)]
        if failures:
            raise CheckFailedError(step.name, partition, failures)
        self.context.tables.write(step.name, partition, frame, fingerprint)
        elapsed = time.monotonic() - started
        log.info("wrote %s/%s: %d rows in %.1fs", step.name, partition, frame.height, elapsed)

    def run_upstream(self, name: str, *, force: bool = False) -> list[RunReport]:
        """Bring a step and its inputs up to date; `force` applies to the step itself only."""
        return [
            self.run(step.name, force=force and step.name == name)
            for step in self.registry.upstream(name)
        ]
