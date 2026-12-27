"""Command line for the Predictive track: `uv run disprop forecast --help`."""

import logging
from datetime import UTC, date, datetime
from typing import Annotated

import typer

from disprop.forecast.ablation_report import ablation_report
from disprop.forecast.comparison import WALK_FORWARD_SPAN, Span
from disprop.forecast.forecasters import ABLATIONS, FEATURES, REPRESENTATIONS
from disprop.forecast.portfolio_coverage import span_partition
from disprop.forecast.report import comparison_report
from disprop.forecast.tasks import TASKS, task_named
from disprop.forecast.walkforward import HOLDOUT
from disprop.pipeline import Runner
from disprop.preregistration import (
    HoldoutClosedError,
    NotFrozenError,
    require_frozen,
    require_opened,
)

app = typer.Typer(
    no_args_is_help=True,
    help="The Predictive track: its forecasts, their comparisons and the product's models.",
)

# The tables the forecasts' rows are built from, in order; the first four hold no outcome.
ROW_STEPS = (
    "event_pairs",
    "event_content",
    "event_tone",
    "pair_features",
    "outcomes",
    "past_outcomes",
)
COMPARISON_STEPS = ("forecast_scores", "forecast_tests", "coverage_tests")

Holdout = Annotated[bool, typer.Option(help="The Final holdout, once opened.")]


def _span(holdout: bool) -> str:
    return HOLDOUT.name if holdout else WALK_FORWARD_SPAN


def _stop(error: Exception) -> typer.Exit:
    typer.echo(str(error), err=True)
    return typer.Exit(1)


Tasks = Annotated[
    list[str] | None,
    typer.Option("--task", help="Only this outcome, as release-transfer; every one without it."),
]
Rebuild = Annotated[
    bool, typer.Option(help="Bring the forecasts' rows up to date with the store first.")
]


@app.command()
def compare(task: Tasks = None, rebuild: Rebuild = False, holdout: Holdout = False) -> None:
    """LightGBM with and without an autoencoder (H4d): forecast and compare what is not yet
    current, outcome by outcome, then print the report.

    A run stopped at any point goes on where it was. The rows it has built are kept even when the
    store has moved on since, as it does every night, so that a refresh does not start the
    evaluation over; --rebuild brings them, and with them every forecast, up to date.
    """
    _evaluate(REPRESENTATIONS, task, rebuild, holdout)


@app.command()
def ablate(task: Tasks = None, rebuild: Rebuild = False, holdout: Holdout = False) -> None:
    """The main model against its ablations, the linear twin and the baselines (H4a to H4c), as
    `compare` runs its own; then the attributions and the portfolio ranges, and the report."""
    _evaluate(ABLATIONS, task, rebuild, holdout)


def _evaluate(suite: str, tasks: list[str] | None, rebuild: bool, holdout: bool) -> None:
    from disprop.cli import _runner

    known = [one.name for one in TASKS]
    if unknown := [name for name in tasks or () if name not in known]:
        raise typer.BadParameter(f"{', '.join(unknown)}: the outcomes are {', '.join(known)}")
    try:
        require_opened() if holdout else require_frozen()
    except (NotFrozenError, HoldoutClosedError) as error:
        raise _stop(error) from error
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    runner = _runner()
    corpus = runner.context.settings.corpus
    for step in ROW_STEPS:
        _build_rows(runner, step, rebuild)
    for name in tasks or known:
        span = Span(corpus, task_named(name), _span(holdout), suite)
        tuned = [one for one in span.forecasters if one.follows is None]
        runner.run("forecast_tuning", [run for one in tuned for run in span.runs(one)])
        runner.run("forecasts", [run for one in span.forecasters for run in span.runs(one)])
        for step in COMPARISON_STEPS:
            runner.run(step, [span.partition])
        if suite == ABLATIONS:
            for step in ("forecast_attributions", "feature_importance"):
                runner.run(step, span.runs(FEATURES))
    if suite == ABLATIONS and not tasks:
        for step in ("portfolio_ranges", "portfolio_coverage"):
            runner.run(step, [span_partition(corpus, _span(holdout))])
    _print(runner, _span(holdout), suite)


def _build_rows(runner: Runner, name: str, rebuild: bool) -> None:
    """Build what is missing of a table, or all that is not current, and say what is kept."""
    step = runner.registry[name]
    partitions = step.partitions(runner.context)
    built = [one for one in partitions if runner.context.tables.exists(name, one)]
    if rebuild or not built:
        runner.run(name)
        return
    runner.run(name, [one for one in partitions if one not in built])
    if any(runner.is_stale(step, one) for one in built):
        typer.echo(
            f"{name}: kept as built, although the store has changed since (--rebuild)", err=True
        )


@app.command()
def train(
    on: Annotated[
        str | None, typer.Option(help="The training day, as 2027-03-01; today without it.")
    ] = None,
) -> None:
    """Fit the product's models on every outcome resolved by a day, as a new version that the
    live forecasts use from then on; the app names the version of each forecast."""
    from disprop.cli import _runner
    from disprop.forecast.product import model_partition

    try:
        require_opened()
    except (NotFrozenError, HoldoutClosedError) as error:
        raise _stop(error) from error
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    day = date.fromisoformat(on) if on else datetime.now(UTC).date()
    runner = _runner()
    corpus = runner.context.settings.corpus
    for step in ROW_STEPS:
        _build_rows(runner, step, rebuild=False)
    runner.run("product_models", [model_partition(corpus, task, day) for task in TASKS])


@app.command()
def serve_history() -> None:
    """Give the walk-forward forecasts and their attributions the shape the app reads; `disprop
    api publish` then serves them."""
    from disprop.cli import _runner

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    runner = _runner()
    ready = [
        one
        for one in runner.registry["impact_forecasts"].partitions(runner.context)
        if runner.context.tables.exists("forecast_attributions", one)
    ]
    runner.run("impact_forecasts", ready)


@app.command()
def verify_log() -> None:
    """Check the Prospective forecast log against the hashes recorded in git."""
    from disprop.api.settings import ApiSettings
    from disprop.forecast.prospective import HASHES, ForecastLog, LogChangedError
    from disprop.preregistration import checkout

    log = ForecastLog(ApiSettings().forecast_log_dir, checkout() / HASHES)
    try:
        count = log.verify()
    except LogChangedError as error:
        raise _stop(error) from error
    typer.echo(f"{len(log.recorded())} closed days with {count} forecasts, none changed")


@app.command()
def report(
    ablations: Annotated[bool, typer.Option(help="The ablations' report instead.")] = False,
    holdout: Holdout = False,
) -> None:
    """Print a comparison as Markdown, from what has been compared so far."""
    from disprop.cli import _runner

    _print(_runner(), _span(holdout), ABLATIONS if ablations else REPRESENTATIONS)


def _print(runner: Runner, name: str, suite: str) -> None:
    """Print the report over the outcomes whose comparison is current, naming those left out, so
    that it never sets results of different forecasts or code beside each other."""
    context, steps = runner.context, [runner.registry[step] for step in COMPARISON_STEPS]
    corpus = context.settings.corpus
    current = []
    for span in (Span(corpus, task, name, suite) for task in TASKS):
        if not all(context.tables.exists(step.name, span.partition) for step in steps):
            continue
        if any(runner.is_stale(step, span.partition) for step in steps):
            typer.echo(f"{span.task.name}: left out, its comparison is not current", err=True)
        elif context.tables.read("forecast_scores", [span.partition]).height:
            current.append(span)
    if not current:
        typer.echo(
            f"no comparison of the {corpus} corpus yet: run `disprop forecast "
            f"{'ablate' if suite == ABLATIONS else 'compare'}` first "
            "(docs/gpu-run.md)",
            err=True,
        )
        raise typer.Exit(1)
    write = ablation_report if suite == ABLATIONS else comparison_report
    typer.echo(write(context.tables, current), nl=False)
