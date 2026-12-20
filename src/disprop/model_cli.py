"""Command line for the language-model servers: `uv run disprop model --help`.

`check` measures, before a long run, whether a server answers a call the same alone as batched
with others, which the cache as the record assumes of batch-invariant serving (ADR-0017), and how
many tokens it reads and writes a second at the configured concurrency. `usage` reads the cache:
the calls each task has made and the tokens they took, and the pace of the last hour.
"""

import json
import sqlite3
import time
from collections import defaultdict
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import typer

from disprop.llm import Completion

app = typer.Typer(
    no_args_is_help=True,
    help="The language-model servers: a check before a run, and the tokens runs have used.",
)


@dataclass(frozen=True)
class _Pass:
    completions: list[Completion]
    seconds: float

    def rate(self, key: str) -> float:
        return sum(int(c.usage.get(key) or 0) for c in self.completions) / self.seconds


def _prompts(calls: int) -> list[str]:
    """Link extraction messages from the corpus's reports, rendered as the step renders them."""
    from disprop.cli import _runner
    from disprop.extraction import WindowPassage, render, windows
    from disprop.steps.annual_reports import filer_name

    context = _runner().context
    tables = context.tables
    corpus = context.settings.corpus
    if not tables.exists("annual_reports", corpus):
        raise typer.BadParameter(f"the {corpus} corpus has no annual reports yet")
    messages: list[str] = []
    for report in tables.read("annual_reports", [corpus]).iter_rows(named=True):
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
        messages += [render(filer, label, window) for window in windows(candidates)]
        if len(messages) >= calls:
            return messages[:calls]
    raise typer.BadParameter(f"the {corpus} corpus has only {len(messages)} extraction windows")


def _run(send: Any, messages: Sequence[str], workers: int) -> _Pass:
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        completions = list(pool.map(send, messages))
    return _Pass(completions, time.monotonic() - started)


@app.command()
def check(
    role: Annotated[str, typer.Option(help="research or prefill: which server.")] = "research",
    calls: Annotated[int, typer.Option(help="Extraction windows to send.")] = 32,
) -> None:
    """Whether the server answers alone as it does batched, and its throughput when batched."""
    from disprop import research_model
    from disprop.cli import _runner
    from disprop.extraction import LINK_TASK

    if role not in ("research", "prefill"):
        raise typer.BadParameter("role is research or prefill")
    context = _runner().context
    client = research_model.client(context, "research" if role == "research" else "prefill")
    concurrency = context.settings.llm_concurrency
    messages = _prompts(calls)

    def send(message: str) -> Completion:
        return client.complete(LINK_TASK, message)

    alone = _run(send, messages, 1)
    batched = _run(send, messages, concurrency)
    reversed_batch = _run(send, list(reversed(messages)), concurrency)
    reversed_batch.completions.reverse()
    same = sum(
        a.content == b.content for a, b in zip(alone.completions, batched.completions, strict=True)
    )
    repeated = sum(
        a.content == b.content
        for a, b in zip(batched.completions, reversed_batch.completions, strict=True)
    )
    typer.echo(f"{calls} extraction calls, {concurrency} at once when batched")
    typer.echo(f"same output alone and batched: {same} of {calls}")
    typer.echo(f"same output in two batches of different order: {repeated} of {calls}")
    typer.echo(
        f"alone: {calls / alone.seconds:.2f} calls/s;"
        f" batched: {calls / batched.seconds:.2f} calls/s,"
        f" {batched.rate('prompt_tokens'):,.0f} prompt and"
        f" {batched.rate('completion_tokens'):,.0f} completion tokens/s"
    )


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
    totals: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0, 0, 0, 0, 0])
    with sqlite3.connect(path) as db:
        rows = db.execute("SELECT task, model, usage, created_at FROM outputs")
        for task, model, recorded, created in rows:
            counts = json.loads(recorded) if recorded else None
            counts = counts if isinstance(counts, dict) else {}
            prompt = int(counts.get("prompt_tokens") or 0)
            completion = int(counts.get("completion_tokens") or 0)
            details = counts.get("prompt_tokens_details") or {}
            cached = int(details.get("cached_tokens") or 0) if isinstance(details, dict) else 0
            total = totals[(task, model)]
            total[0] += 1
            total[1] += prompt
            total[2] += completion
            total[3] += cached
            if datetime.fromisoformat(created) >= since:
                total[4] += prompt
                total[5] += completion
    seconds = hours * 3600
    typer.echo(
        f"{'task':<22} {'model':<24} {'calls':>8} {'prompt/call':>11} {'output/call':>11}"
        f" {'cached':>7} {'prompt/s':>9} {'output/s':>9}"
    )
    for (task, model), (count, prompt, completion, cached, recent_in, recent_out) in sorted(
        totals.items()
    ):
        typer.echo(
            f"{task:<22} {model[:24]:<24} {count:>8,} {prompt / count:>11,.0f}"
            f" {completion / count:>11,.0f} {cached / max(prompt, 1):>7.0%}"
            f" {recent_in / seconds:>9,.0f} {recent_out / seconds:>9,.0f}"
        )
