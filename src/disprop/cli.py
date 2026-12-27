"""Command line: `uv run disprop --help`."""

import logging
from pathlib import Path
from typing import Annotated

import typer

from disprop.api.cli import app as api_app
from disprop.config import Settings
from disprop.forecast.cli import app as forecast_app
from disprop.gold import cli as gold_cli
from disprop.hypotheses_cli import app as hypotheses_app
from disprop.live.cli import app as live_app
from disprop.model_cli import app as model_app
from disprop.pipeline import Context, Runner
from disprop.raw import RawStore
from disprop.registry import build_registry
from disprop.sources import RATE_LIMITS
from disprop.tables import Tables

app = typer.Typer(no_args_is_help=True, add_completion=False)
app.add_typer(api_app, name="api")
app.add_typer(forecast_app, name="forecast")
app.add_typer(gold_cli.app, name="gold")
app.add_typer(hypotheses_app, name="hypotheses")
app.add_typer(live_app, name="live")
app.add_typer(model_app, name="model")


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
def backup(
    destination: Annotated[Path, typer.Argument(help="A folder on storage of your own.")],
    tables: Annotated[
        bool, typer.Option(help="Also the tables and the serving database, which can be rebuilt.")
    ] = True,
) -> None:
    """Copy the store: the forecast log, the app's state, the models' outputs, the raw files."""
    from disprop.api.settings import ApiSettings
    from disprop.backup import backup as copy

    copy(ApiSettings(), destination, typer.echo, tables=tables)


@app.command()
def steps(
    stale: Annotated[
        bool, typer.Option(help="Also count each step's stale and missing partitions.")
    ] = False,
) -> None:
    """List the pipeline steps in dependency order."""
    runner = _runner()
    tables = runner.context.tables
    for step in runner.registry:
        stored = len(tables.partitions(step.name))
        kind = "volatile" if step.volatile else "derived"
        inputs = ", ".join(step.inputs) or "-"
        line = f"{step.name:<20} v{step.version:<3} {kind:<9} {stored:>6} partitions <- {inputs}"
        if stale:
            line += f"  [{_staleness(runner, step.name)}]"
        typer.echo(line)


def _staleness(runner: Runner, name: str) -> str:
    """How many of a step's partitions are missing or stale, or why that cannot be told yet."""
    step = runner.registry[name]
    try:
        partitions = list(step.partitions(runner.context))
        missing = [p for p in partitions if not runner.context.tables.exists(name, p)]
        if step.volatile:
            return f"{len(missing)} missing"
        stale = sum(runner.is_stale(step, p) for p in partitions if p not in missing)
    except Exception as error:  # an input not built yet, or a model server not configured
        return f"unknown: {str(error)[:60]}"
    return f"{len(missing)} missing, {stale} stale"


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
