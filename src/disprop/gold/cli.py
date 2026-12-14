"""`disprop gold`: draw the Gold set, label it and measure against it (spec 9.1)."""

import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated

import polars as pl
import typer
import uvicorn

from disprop import research_model
from disprop.config import Settings
from disprop.gold import draw
from disprop.gold.evaluate import evaluate
from disprop.gold.guide import read_guide
from disprop.gold.labels import LABELS
from disprop.gold.manifest import run_manifest
from disprop.gold.sampling import DEVELOPMENT, SEED, SPLITS
from disprop.gold.store import GoldStore
from disprop.gold.tool import Workbench, create_app
from disprop.pipeline import Context
from disprop.raw import RawStore
from disprop.sources import RATE_LIMITS
from disprop.tables import Tables

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)


def _store(settings: Settings) -> GoldStore:
    return GoldStore(settings.gold_dir)


def _workbench() -> Workbench:
    settings = Settings()
    context = Context(
        settings=settings,
        tables=Tables(settings.tables_dir),
        raw=RawStore(settings.raw_dir),
        rate_limits=RATE_LIMITS,
    )
    return Workbench(context, _store(settings), read_guide())


@app.command("draw")
def draw_command() -> None:
    """Draw the next phase: the units from the store's frames, then the items within them.

    The items need the units' documents: run the document steps with DISPROP_CORPUS=gold between
    the two phases.
    """
    settings = Settings()
    tables = Tables(settings.tables_dir)
    store = _store(settings)
    if not store.units_path.exists():
        units = draw.draw_units(draw.frames_from(tables, SEED), SEED)
        manifest = run_manifest(
            tables,
            {"filings": None, "event_filings": None, "universe": None, "sessions": None},
            seed=SEED,
            counts=_counts(units),
        )
        store.write_units(units, manifest)
        typer.echo(f"drew {units.height} units into {store.units_path}")
        return
    if store.items_path.exists():
        typer.echo("the Gold set is drawn; labels refer to its items, so it is never redrawn")
        return
    units = store.units()
    passages = draw.corpus_passages(tables, units)
    screens = draw.corpus_screens(tables, units)
    items = draw.draw_items(units, passages, screens, SEED)
    manifest = run_manifest(
        tables,
        {
            "annual_report_passages": passages.get_column("accession").unique().to_list(),
            "disclosure_screens": screens.get_column("accession").to_list(),
        },
        seed=SEED,
        counts=_counts(items),
    )
    store.write_items(items, manifest)
    typer.echo(f"drew {items.height} items into {store.items_path}")


def _counts(frame: pl.DataFrame) -> dict[str, int]:
    counts = frame.group_by("component", "split").len().sort("component", "split")
    return {f"{row[0]}/{row[1]}": row[2] for row in counts.iter_rows()}


@app.command()
def label(
    port: Annotated[int, typer.Option(help="The port on this machine.")] = 8765,
) -> None:
    """Serve the labeling tool on this machine only, at http://127.0.0.1:PORT."""
    workbench = _workbench()
    typer.echo(f"labeling at http://127.0.0.1:{port}")
    uvicorn.run(create_app(workbench), host="127.0.0.1", port=port, log_level="warning")


@app.command()
def status() -> None:
    """Each component's items, labels and time spent."""
    workbench = _workbench()
    for component in LABELS:
        if workbench.items(component).is_empty():
            continue
        progress = workbench.progress(component)
        hours = progress["seconds"] / 3600
        typer.echo(
            f"{progress['title']:<26} {progress['labeled']:>5} of {progress['items']:>5} labeled, "
            f"{progress['remaining']:>5} to go, {progress['blind']:>4} blind, {hours:.1f} h"
        )


@app.command("evaluate")
def evaluate_command(
    split: Annotated[str, typer.Option(help="development or test.")] = DEVELOPMENT,
) -> None:
    """Measure the Research model's outputs in the store against the labels of one split.

    Writes the measures with their Run manifest under data/gold/evaluations and prints them.
    """
    if split not in SPLITS:
        raise typer.BadParameter(f"the split is one of {', '.join(SPLITS)}")
    workbench = _workbench()
    context, store = workbench.context, workbench.store
    try:
        config = research_model.model_config(context)
        model: dict[str, object] | None = {
            "model": config.model,
            "revision": config.revision,
            "runtime": config.runtime,
        }
    except RuntimeError:
        model = None
    labels = {
        component: hashlib.sha256(path.read_bytes()).hexdigest()
        for component in LABELS
        if (path := store.labels_path(component)).exists()
    }
    report = {
        "manifest": run_manifest(
            context.tables,
            {},
            research_model=model,
            labels=labels,
            guide=workbench.guide.digest,
            sample=store.manifest(),
        ),
        **evaluate(context, store, split),
    }
    target = context.settings.data_dir / "gold" / "evaluations"
    target.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = target / f"{split}-{stamp}.json"
    path.write_text(json.dumps(report, indent=2, default=str) + "\n")
    typer.echo(json.dumps({key: report[key] for key in report if key != "manifest"}, indent=2))
    typer.echo(f"written to {path}")
