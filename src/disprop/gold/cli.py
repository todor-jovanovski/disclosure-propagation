"""`disprop gold`: draw the Gold set, label it and measure against it (spec 9.1)."""

import polars as pl
import typer

from disprop.config import Settings
from disprop.gold import draw
from disprop.gold.manifest import run_manifest
from disprop.gold.sampling import SEED
from disprop.gold.store import GoldStore
from disprop.tables import Tables

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)


def _store(settings: Settings) -> GoldStore:
    return GoldStore(settings.gold_dir)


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
