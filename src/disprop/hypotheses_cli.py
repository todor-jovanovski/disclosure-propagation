"""Command line for the Explanatory track and RQ1: `uv run disprop hypotheses --help`.

`run` brings the tests up to date and prints their report. The hundred Rewired placebos take hours,
so they run on their own (`placebos`), one partition a seed; a report says how many it rests on.
"""

import logging
from typing import Annotated

import typer

from disprop.hypotheses_report import explanatory_report, network_report
from disprop.pipeline import Runner
from disprop.preregistration import (
    HoldoutClosedError,
    NotFrozenError,
    require_frozen,
    require_opened,
)
from disprop.steps.hypotheses import HOLDOUT_SPAN, MAIN_SPAN, PSEUDO, REWIRED_SEEDS

app = typer.Typer(no_args_is_help=True, help="The Explanatory track's tests, and RQ1's measures.")

# What the tests are built from, in order; those before `outcomes` hold none.
BUILD = (
    "event_pairs",
    "event_content",
    "effective_spreads",
    "revenue_growth",
    "h1_pairs",
    "outcomes",
    "h1_panel",
)
Holdout = Annotated[bool, typer.Option(help="With the Final holdout, once opened (HL).")]


def _start(holdout: bool = False) -> Runner:
    from disprop.cli import _runner

    try:
        require_opened() if holdout else require_frozen()
    except (NotFrozenError, HoldoutClosedError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    return _runner()


@app.command()
def run(holdout: Holdout = False) -> None:
    """Test H1, H2 and H3, with HL once the Final holdout is opened, and print the report."""
    runner = _start(holdout)
    for step in BUILD:
        runner.run(step)
    partition = _partition(runner, holdout)
    for step in ("explanatory_panel", "source_panel", "hypothesis_tests", "drift_portfolios"):
        runner.run(step, [partition])
    runner.run("placebo_tests", [f"{runner.context.settings.corpus}-{PSEUDO}"])
    typer.echo(explanatory_report(runner.context.tables, partition), nl=False)


@app.command()
def placebos(
    count: Annotated[
        int, typer.Option(help="How many Rewired placebos, from the first seed on.")
    ] = (len(REWIRED_SEEDS)),
) -> None:
    """Compute the Rewired placebos; one stopped at any point goes on where it was."""
    runner = _start()
    corpus = runner.context.settings.corpus
    runner.run("placebo_tests", [f"{corpus}-rewired_{seed}" for seed in REWIRED_SEEDS[:count]])


@app.command()
def report(holdout: Holdout = False) -> None:
    """Print the tests' report as Markdown, from what has been computed so far."""
    from disprop.cli import _runner

    runner = _runner()
    partition = _partition(runner, holdout)
    if not runner.context.tables.exists("hypothesis_tests", partition):
        typer.echo("no tests yet: run `disprop hypotheses run` first", err=True)
        raise typer.Exit(1)
    typer.echo(explanatory_report(runner.context.tables, partition), nl=False)


@app.command()
def network() -> None:
    """Compare the extracted network with XBRL's tagged customers and the baselines (RQ1); it reads
    no outcome, so it runs before the Pre-registration."""
    from disprop.cli import _runner

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    runner = _runner()
    for step in ("concentration_pairs", "network_quality"):
        runner.run(step)
    typer.echo(network_report(runner.context.tables), nl=False)


def _partition(runner: Runner, holdout: bool) -> str:
    return f"{runner.context.settings.corpus}-{HOLDOUT_SPAN if holdout else MAIN_SPAN}"
