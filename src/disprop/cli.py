"""Command line: `uv run disprop --help`."""

import logging
from typing import Annotated

import typer

from disprop.api.cli import app as api_app
from disprop.config import Settings
from disprop.gold import cli as gold_cli
from disprop.live.cli import app as live_app
from disprop.pipeline import Context, Runner
from disprop.raw import RawStore
from disprop.sources import RATE_LIMITS
from disprop.steps import build_registry
from disprop.tables import Tables

app = typer.Typer(no_args_is_help=True, add_completion=False)
app.add_typer(api_app, name="api")
app.add_typer(gold_cli.app, name="gold")
app.add_typer(live_app, name="live")


def _runner() -> Runner:
    settings = Settings()
    context = Context(
        settings=settings,
        tables=Tables(settings.tables_dir),
        raw=RawStore(settings.raw_dir),
        rate_limits=RATE_LIMITS,
    )
    return Runner(build_registry(), context)


@app.command()
def steps() -> None:
    """List the pipeline steps in dependency order."""
    runner = _runner()
    for step in runner.registry:
        stored = len(runner.context.tables.partitions(step.name))
        kind = "volatile" if step.volatile else "derived"
        inputs = ", ".join(step.inputs) or "-"
        typer.echo(
            f"{step.name:<20} v{step.version:<3} {kind:<9} {stored:>6} partitions <- {inputs}"
        )


@app.command()
def run(
    step: str,
    partition: Annotated[
        list[str] | None, typer.Option("--partition", "-p", help="Only these partitions.")
    ] = None,
    force: Annotated[bool, typer.Option(help="Recompute even if up to date.")] = False,
    upstream: Annotated[bool, typer.Option(help="Bring its inputs up to date first.")] = False,
) -> None:
    """Compute a step's stale partitions."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    runner = _runner()
    if upstream:
        reports = runner.run_upstream(step, force=force)
    else:
        reports = [runner.run(step, partition, force=force)]
    for report in reports:
        typer.echo(f"{report.step}: {len(report.computed)} computed, {len(report.skipped)} current")
