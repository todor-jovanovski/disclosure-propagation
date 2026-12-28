"""Command line for the language-model servers: `uv run disprop model --help`.

`check` measures, before a long run, how often a server answers a call the same alone as batched
with others, since a rerun would repeat the record no more closely (ADR-0017), and how many tokens
it reads and writes a second at the configured concurrency, by which its settings are chosen
(docs/gpu-run.md). `usage` reads the cache: the calls each task has made, those cut off at their
token budget and the tokens they took, and the pace of the last hour. `stability` measures how
much the Shock statements change when they are read again, and when the prompt is reworded
(spec 9.1).
"""

import json
import sqlite3
import time
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import islice
from typing import Annotated, Any

import typer

from disprop.llm import CUT_OFF, Completion, LlmClient, Task
from disprop.pipeline import Context

app = typer.Typer(
    no_args_is_help=True,
    help="The language-model servers: a check before a run, and the tokens runs have used.",
)


# A task and the message to send it.
type _Call = tuple[Task[Any], str]
# Consecutive paragraphs of a disclosure, each with its document's description.
type _Window = Sequence[tuple[str, str]]


def _cached_tokens(usage: Mapping[str, Any]) -> int:
    """The prompt tokens a server took from its prefix cache, where it reports them."""
    details = usage.get("prompt_tokens_details")
    return int(details.get("cached_tokens") or 0) if isinstance(details, dict) else 0


@dataclass(frozen=True)
class _Pass:
    completions: list[Completion]
    seconds: float

    def tokens(self, key: str) -> int:
        return sum(int(completion.usage.get(key) or 0) for completion in self.completions)

    def same_as(self, other: "_Pass") -> int:
        """How many calls got the same output in both passes."""
        pairs = zip(self.completions, other.completions, strict=True)
        return sum(one.content == another.content for one, another in pairs)

    def pace(self) -> str:
        prompt = self.tokens("prompt_tokens")
        cached = sum(_cached_tokens(completion.usage) for completion in self.completions)
        return (
            f"{len(self.completions) / self.seconds:.2f} calls/s,"
            f" {prompt / self.seconds:,.0f} prompt tokens/s"
            f" ({cached / max(prompt, 1):.0%} from the prefix cache),"
            f" {self.tokens('completion_tokens') / self.seconds:,.0f} output tokens/s"
        )


def _link_calls(context: Context) -> Iterator[_Call]:
    """Link extraction's calls over the corpus's reports, as the step makes them."""
    from disprop.extraction import LINK_TASK, WindowPassage, render, windows
    from disprop.steps.annual_reports import filer_name

    tables = context.tables
    if not tables.exists("annual_reports", context.settings.corpus):
        return
    for report in tables.read("annual_reports", [context.settings.corpus]).iter_rows(named=True):
        accession = report["accession"]
        if not tables.exists("annual_report_passages", accession):
            continue
        passages = tables.read("annual_report_passages", [accession]).filter("selected")
        candidates = [
            WindowPassage(row["passage"], row["section"], row["heading"], row["text"])
            for row in passages.sort("passage").iter_rows(named=True)
        ]
        documents = tables.read("annual_report_documents", [accession])
        filer = filer_name(context, documents, report["cik"])
        label = f"{report['form']} accepted {report['accepted_at'].date().isoformat()}"
        for window in windows(candidates):
            yield LINK_TASK, render(filer, label, window)


def _statement_windows(
    context: Context, accession: str, *, masked: bool = True
) -> tuple[Sequence[_Window], Callable[[_Window], str]]:
    """A disclosure's windows for the Shock statement task, and how the step writes one to it."""
    from disprop.statements import narrative, render, window_text, windows
    from disprop.steps.disclosures import disclosure, disclosure_blocks
    from disprop.steps.masking import source_mask

    filing = disclosure(context, accession)
    mask = source_mask(context, filing["cik"], filing["accepted_at"]) if masked else str
    accepted = filing["accepted_at"].date().isoformat()

    def message(window: _Window) -> str:
        return render(filing["form"], filing["items"] or [], accepted, mask(window_text(window)))

    return windows(narrative(disclosure_blocks(context, accession))), message


def _statement_calls(context: Context) -> Iterator[_Call]:
    """The Shock statement task's calls over the corpus's earnings releases, without Masking,
    which needs brand names the model has yet to read."""
    import polars as pl

    from disprop.statements import STATEMENT_TASK

    tables = context.tables
    if not tables.exists("disclosures", context.settings.corpus):
        return
    disclosures = tables.read("disclosures", [context.settings.corpus])
    for accession in disclosures.filter(pl.col("event_class") == "earnings")["accession"]:
        if tables.exists("disclosure_documents", accession):
            windows, message = _statement_windows(context, accession, masked=False)
            for window in windows:
                yield STATEMENT_TASK, message(window)


def _calls(context: Context, count: int) -> list[_Call]:
    """Different calls of the two tasks that take the most GPU time, in turn."""
    pairs = zip(_link_calls(context), _statement_calls(context), strict=False)
    calls = list(islice((call for pair in pairs for call in pair), count))
    if len(calls) < count:
        raise typer.BadParameter(
            f"the {context.settings.corpus} corpus has only {len(calls)} calls to send:"
            " fetch its documents with `disprop model run --documents`"
        )
    return calls


def _send(client: LlmClient, calls: Sequence[_Call], workers: int) -> _Pass:
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        completions = list(pool.map(lambda call: client.complete(*call), calls))
    return _Pass(completions, time.monotonic() - started)


@app.command()
def run(
    documents: Annotated[
        bool, typer.Option(help="First fetch and read the corpus's documents, which needs no GPU.")
    ] = False,
) -> None:
    """Every language-model step of the corpus, and the rows built from them, in order.

    A run stopped at any point goes on where it was. A step whose partitions fail twice is gone
    past if they are few, and named at the end.
    """
    import logging

    from disprop import research_model
    from disprop.cli import _runner
    from disprop.stages import DOCUMENT_STEPS, MODEL_STAGE, StageStoppedError, run_stage

    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(message)s")
    runner = _runner()
    corpus = runner.context.settings.corpus
    started = time.monotonic()

    def report(line: str) -> None:
        typer.echo(f"{datetime.now():%m-%d %H:%M} {line}")

    try:
        if documents:
            run_stage(runner, DOCUMENT_STEPS, report)
        research_model.model_config(runner.context)
        failed = run_stage(runner, MODEL_STAGE, report)
    except (StageStoppedError, RuntimeError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    report(f"the {corpus} corpus is done in {(time.monotonic() - started) / 3600:.1f} hours")
    for step, partitions in failed.items():
        typer.echo(f"missing in {step}: {', '.join(partitions[:20])}", err=True)


@app.command()
def check(
    role: Annotated[str, typer.Option(help="research or prefill: which server.")] = "research",
    calls: Annotated[
        int, typer.Option(help="Calls sent alone and in two batches, whose outputs are compared.")
    ] = 32,
    load: Annotated[
        int, typer.Option(help="Further calls sent at once, which measure the pace; 0 for none.")
    ] = 1_000,
) -> None:
    """How often the server answers alone as it does batched, and its pace under a full load.

    The pace is measured on calls the server has not seen, since it answers a repeated one from
    its prefix cache.
    """
    from disprop import research_model
    from disprop.cli import _runner

    if role not in ("research", "prefill"):
        raise typer.BadParameter("role is research or prefill")
    context = _runner().context
    client = research_model.client(context, "research" if role == "research" else "prefill")
    concurrency = context.settings.llm_concurrency
    sent = _calls(context, calls + load)
    compared, fresh = sent[:calls], sent[calls:]

    if compared:
        alone = _send(client, compared, 1)
        batched = _send(client, compared, concurrency)
        reordered = _send(client, compared[::-1], concurrency)
        reordered = _Pass(reordered.completions[::-1], reordered.seconds)
        typer.echo(f"same output alone and batched: {alone.same_as(batched)} of {calls}")
        typer.echo(
            f"same output in two batches of different order: {batched.same_as(reordered)}"
            f" of {calls}"
        )
        typer.echo(f"alone: {alone.pace()}")
    if fresh:
        loaded = _send(client, fresh, concurrency)
        cut_off = sum(completion.cut_off for completion in loaded.completions)
        typer.echo(f"{concurrency} at once: {loaded.pace()}")
        typer.echo(f"cut off at the token budget: {cut_off} of {load}")


@app.command()
def stability(
    disclosures: Annotated[int, typer.Option(help="Event disclosures to read again.")] = 50,
) -> None:
    """How far the Shock statements change when they are read again, and under a reworded prompt."""
    from disprop import research_model
    from disprop.cli import _runner
    from disprop.stability import FIELDS, Agreement, readings
    from disprop.steps.events import event_disclosure_accessions

    context = _runner().context
    client = research_model.client(context)
    sent = [
        (window, message)
        for accession in event_disclosure_accessions(context)[:disclosures]
        for windows, message in [_statement_windows(context, accession)]
        for window in windows
    ]
    read = context.map_calls(lambda each: readings(client, *each), sent)
    again, reworded = Agreement(), Agreement()
    for recorded, second, other in filter(None, read):
        again.add(recorded, second)
        reworded.add(recorded, other)

    def row(name: str, first: str, second: str, third: str) -> None:
        typer.echo(f"{name:<24} {first:>10} {second:>10} {third:>10}")

    typer.echo(f"{len(sent)} windows, of which {read.count(None)} left out as cut off")
    row("", "recorded", "read again", "reworded")
    row("statements", f"{again.first:,}", f"{again.second:,}", f"{reworded.second:,}")
    row("in the record too", "", f"{again.overlap:.1%}", f"{reworded.overlap:.1%}")
    kept = again.fields(), reworded.fields()
    for name in FIELDS if all(kept) else ():
        row(f"same {name}", "", *(f"{fields[name]:.1%}" for fields in kept))


@dataclass
class _Usage:
    """What a task has asked of a model, and the tokens of the recent window."""

    calls: int = 0
    cut_off: int = 0
    prompt: int = 0
    output: int = 0
    cached: int = 0
    recent_prompt: int = 0
    recent_output: int = 0


@app.command()
def usage(
    hours: Annotated[
        float, typer.Option(help="The recent window the pace is measured over.")
    ] = 1.0,
) -> None:
    """Calls and tokens per task and model from the cache, and the pace of the recent window."""
    from disprop.config import Settings

    path = Settings().llm_cache
    if not path.exists():
        raise typer.BadParameter(f"no cache at {path}")
    since = datetime.now(UTC) - timedelta(hours=hours)
    totals: dict[tuple[str, str], _Usage] = defaultdict(_Usage)
    with sqlite3.connect(path) as db:
        rows = db.execute(
            "SELECT task, model, output = ?, usage, created_at FROM outputs", (CUT_OFF,)
        )
        for task, model, cut_off, recorded, created in rows:
            counts = json.loads(recorded) if recorded else None
            counts = counts if isinstance(counts, dict) else {}
            prompt = int(counts.get("prompt_tokens") or 0)
            output = int(counts.get("completion_tokens") or 0)
            total = totals[(task, model)]
            total.calls += 1
            total.cut_off += cut_off
            total.prompt += prompt
            total.output += output
            total.cached += _cached_tokens(counts)
            if datetime.fromisoformat(created) >= since:
                total.recent_prompt += prompt
                total.recent_output += output
    seconds = hours * 3600
    typer.echo(
        f"{'task':<22} {'model':<24} {'calls':>8} {'cut off':>7} {'prompt/call':>11}"
        f" {'output/call':>11} {'cached':>7} {'prompt/s':>9} {'output/s':>9}"
    )
    for (task, model), total in sorted(totals.items()):
        typer.echo(
            f"{task:<22} {model[:24]:<24} {total.calls:>8,} {total.cut_off:>7,}"
            f" {total.prompt / total.calls:>11,.0f} {total.output / total.calls:>11,.0f}"
            f" {total.cached / max(total.prompt, 1):>7.0%}"
            f" {total.recent_prompt / seconds:>9,.0f} {total.recent_output / seconds:>9,.0f}"
        )
