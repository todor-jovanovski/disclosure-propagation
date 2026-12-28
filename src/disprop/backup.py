"""Backing up what cannot be computed again, or only slowly (spec 17, ADR-0021).

In order of what it would cost to lose: the Prospective forecast log and the app's state, which
exist once; the language models' output cache, weeks of a GPU; the raw store, days of downloads;
and the tables and the serving database, which the steps rebuild from those. SQLite files are
copied through SQLite, so a copy taken while the live loop writes is whole; everything else is
written once or renamed into place, so `rsync` takes it as it is. Nothing is deleted at the
destination.
"""

import sqlite3
import subprocess
from collections.abc import Callable
from pathlib import Path

from disprop.api.settings import ApiSettings


def backup(
    settings: ApiSettings, destination: Path, report: Callable[[str], None], *, tables: bool
) -> None:
    """Copy the store to `destination`; without `tables`, only what cannot be rebuilt."""
    destination.mkdir(parents=True, exist_ok=True)
    root = settings.data_dir
    databases = [settings.state_path, settings.llm_cache]
    for database in databases:
        if database.exists():
            target = destination / database.relative_to(root)
            _copy_database(database, target)
            report(f"{target}: {target.stat().st_size / 2**20:,.0f} MB")
    folders = [settings.forecast_log_dir, settings.raw_dir]
    if tables:
        folders += [settings.tables_dir, settings.serving_path.parent]
    for folder in folders:
        if folder.exists():
            target = destination / folder.relative_to(root)
            target.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["rsync", "-a", "--exclude", "*.tmp", f"{folder}/", f"{target}/"], check=True
            )
            report(f"{target}: copied")


def _copy_database(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.partial")
    partial.unlink(missing_ok=True)
    with sqlite3.connect(source) as live, sqlite3.connect(partial) as copy:
        live.backup(copy)
    partial.replace(target)
