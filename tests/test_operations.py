"""The live system's alerts and the backup."""

import sqlite3
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest

from disprop.api.alerts import alerts
from disprop.api.models import LiveStatus
from disprop.api.publish import publish
from disprop.api.serving import Serving
from disprop.api.settings import ApiSettings
from disprop.backup import backup
from disprop.steps.live import LIVE_FILINGS_SCHEMA
from tests import serving_store
from tests.serving_store import at

NOW = at(date(2022, 12, 1), 12)
WELL = LiveStatus(polled_at=NOW - timedelta(minutes=1), pushed_at=None, error=None, push_error=None)


def _filings(waits: list[float], missed: int) -> pl.DataFrame:
    rows = [
        {"cik": 1, "accession": f"a{number}", "form": "8-K", "filed": date(2022, 11, 30),
         "accepted_at": NOW - timedelta(hours=number),
         "detected_at": NOW - timedelta(hours=number) + timedelta(minutes=wait),
         "via": "daily_index" if number < missed else "feed"}
        for number, wait in enumerate(waits)
    ]  # fmt: skip
    return pl.DataFrame(rows, schema=LIVE_FILINGS_SCHEMA)


@pytest.mark.parametrize(
    ("waits", "missed", "expected"),
    [
        ([1.0] * 50, 0, []),
        ([1.0] * 45 + [40.0] * 5, 0, ["One filing in twenty"]),
        ([1.0] * 50, 5, ["The feed missed 5"]),
        # Too few to say anything.
        ([90.0] * 5, 5, []),
    ],
)
def test_the_feed_and_its_latency_are_watched(
    tmp_path: Path, waits: list[float], missed: int, expected: list[str]
) -> None:
    tables = serving_store.build(tmp_path / "tables")
    tables.write("live_filings", "2022-11-30", _filings(waits, missed), "test")
    publish(tables, tmp_path / "serving.duckdb")
    view = Serving(tmp_path / "serving.duckdb").view(NOW)
    found = alerts(view, WELL, NOW)
    assert len(found) == len(expected)
    assert all(alert.startswith(start) for alert, start in zip(found, expected, strict=True))
    silent = WELL.model_copy(update={"polled_at": NOW - timedelta(hours=2), "error": "HTTP 503"})
    assert len(alerts(view, silent, NOW)) == len(expected) + 2
    # A system that never ran live has nothing to watch.
    assert alerts(view, None, NOW) == []
    view.close()


def test_a_group_whose_ranges_stop_holding_is_named(tmp_path: Path) -> None:
    tables = serving_store.build(tmp_path / "tables", forecasts=True)
    forecasts = tables.read("impact_forecasts")
    missed = forecasts.with_columns(
        pl.when(pl.col("cik") < 104).then(pl.lit(0.5)).otherwise("realized").alias("realized")
    )
    for name, frame, drifted in (("held", forecasts, False), ("missed", missed, True)):
        tables.write("impact_forecasts", "all", frame, name)
        publish(tables, tmp_path / f"{name}.duckdb")
        view = Serving(tmp_path / f"{name}.duckdb").view(NOW)
        found = alerts(view, WELL, NOW)
        assert any("ranges of transfer held" in alert for alert in found) is drifted
        view.close()


def test_a_backup_holds_the_state_as_it_was(tmp_path: Path) -> None:
    settings = ApiSettings(_env_file=None, data_dir=tmp_path / "data")  # type: ignore[call-arg]
    settings.state_path.parent.mkdir(parents=True)
    live = sqlite3.connect(settings.state_path)
    live.execute("CREATE TABLE holdings (cik INTEGER)")
    live.execute("INSERT INTO holdings VALUES (1)")
    live.commit()
    # A write under way does not reach the copy.
    live.execute("INSERT INTO holdings VALUES (2)")
    for folder in (settings.raw_dir, settings.tables_dir, settings.forecast_log_dir):
        folder.mkdir(parents=True)
        (folder / "file").write_text("kept")
        (folder / "file.tmp").write_text("half written")
    target = tmp_path / "copy"
    said: list[str] = []

    backup(settings, target, said.append, tables=False)

    copied = sqlite3.connect(target / "app" / "state.sqlite")
    assert copied.execute("SELECT cik FROM holdings").fetchall() == [(1,)]
    assert (target / "raw" / "file").read_text() == "kept"
    assert not (target / "raw" / "file.tmp").exists() and not (target / "tables").exists()
    backup(settings, target, said.append, tables=True)
    assert (target / "tables" / "file").exists()
    live.close()
