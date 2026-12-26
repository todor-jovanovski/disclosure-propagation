"""Command line for the Predictive track: `uv run disprop forecast --help`."""

import logging
from typing import Annotated

import typer

from disprop.config import Settings
from disprop.forecast.comparison import WALK_FORWARD_SPAN, Span
from disprop.forecast.forecasters import forecasters_of
from disprop.forecast.report import NothingComparedError, comparison_report
from disprop.forecast.tasks import TASKS, task_named
from disprop.forecast.walkforward import HOLDOUT
from disprop.preregistration import (
    HoldoutClosedError,
    NotFrozenError,
    require_frozen,
    require_opened,
)
from disprop.tables import Tables

app = typer.Typer(
    no_args_is_help=True,
    help="The Predictive track: LightGBM with and without an autoencoder, compared.",
)

# The tables the forecasts read, in order; the first three hold no outcome.
ROW_STEPS = ("event_pairs", "event_content", "pair_features", "outcomes", "past_outcomes")
COMPARISON_STEPS = ("forecast_scores", "forecast_tests", "coverage_tests")

Holdout = Annotated[bool, typer.Option(help="The Final holdout, once opened.")]


def _span(holdout: bool) -> str:
    return HOLDOUT.name if holdout else WALK_FORWARD_SPAN


def _stop(error: Exception) -> typer.Exit:
    typer.echo(str(error), err=True)
    return typer.Exit(1)


@app.command()
def compare(
    task: Annotated[
        list[str] | None,
        typer.Option(help="Only this outcome, as release-transfer; every one without it."),
    ] = None,
    holdout: Holdout = False,
) -> None:
    """Forecast and compare what is not yet current, outcome by outcome, then print the report.

    A run stopped at any point goes on where it was.
    """
    from disprop.cli import _runner

    known = [one.name for one in TASKS]
    if unknown := [name for name in task or () if name not in known]:
        raise typer.BadParameter(f"{', '.join(unknown)}: the outcomes are {', '.join(known)}")
    try:
        require_opened() if holdout else require_frozen()
    except (NotFrozenError, HoldoutClosedError) as error:
        raise _stop(error) from error
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    runner = _runner()
    corpus = runner.context.settings.corpus
    for step in ROW_STEPS:
        runner.run(step)
    for name in task or known:
        span = Span(corpus, task_named(name), _span(holdout))
        forecasters = forecasters_of(span.task)
        tuned = [one for one in forecasters if one.follows is None]
        runner.run("forecast_tuning", [run for one in tuned for run in span.runs(one)])
        runner.run("forecasts", [run for one in forecasters for run in span.runs(one)])
        for step in COMPARISON_STEPS:
            runner.run(step, [span.partition])
    _print(holdout)


@app.command()
def report(holdout: Holdout = False) -> None:
    """Print the comparison as Markdown, from what has been compared so far."""
    _print(holdout)


def _print(holdout: bool) -> None:
    settings = Settings()
    try:
        text = comparison_report(Tables(settings.tables_dir), settings.corpus, _span(holdout))
    except NothingComparedError as error:
        raise _stop(error) from error
    typer.echo(text, nl=False)
