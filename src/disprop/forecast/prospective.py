"""The Prospective forecast log (spec 15, ADR-0019): every live forecast, written before its
outcome exists.

A forecast is one line of JSON in the file of the day it was made on, only ever appended to. After
a day ends its file is closed by a line in `forecast-log/hashes.csv` in the repository: the date,
how many forecasts the file holds, and a SHA-256 over the file and the line before, so the chain
shows any later change of any day. The live loop commits that line, and the commit's push dates it
for others; the log itself stays out of git, since it rests on personal-use prices (ADR-0018).
"""

import hashlib
import json
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl

from disprop.forecast.product import LIVE_FORECASTS_SCHEMA

HASHES = Path("forecast-log/hashes.csv")
HEADER = "date,forecasts,sha256"
# The chain's start, before any day.
GENESIS = "0" * 64


class LogChangedError(RuntimeError):
    """A closed day's file no longer hashes to what was recorded."""


class ForecastLog:
    def __init__(self, folder: Path, hashes: Path) -> None:
        self.folder, self.hashes = folder, hashes

    def _file(self, day: date) -> Path:
        return self.folder / f"{day.isoformat()}.jsonl"

    def append(self, forecasts: pl.DataFrame) -> None:
        """Write forecasts to the file of the day (UTC) each was made on, unless it is closed."""
        self.folder.mkdir(parents=True, exist_ok=True)
        closed = {day for day, _, _ in self.recorded()}
        dated = forecasts.with_columns(pl.col("known_at").dt.date().alias("_day"))
        for (day,), rows in dated.group_by("_day", maintain_order=True):
            assert isinstance(day, date)
            if day in closed:
                raise LogChangedError(f"{day} is closed: a forecast cannot join it")
            with self._file(day).open("a") as file:
                for row in rows.drop("_day").iter_rows(named=True):
                    file.write(json.dumps(row, default=_plain, sort_keys=True) + "\n")

    def read(self) -> pl.DataFrame:
        """Every forecast logged, in order of the days."""
        frames = [
            pl.read_ndjson(path, schema=_TEXT_SCHEMA).with_columns(
                *(
                    pl.col(name).str.to_datetime(time_zone="UTC", time_unit="us")
                    for name in ("known_at", "resolved_at")
                ),
                pl.col("session").str.to_date(),
            )
            for path in sorted(self.folder.glob("*.jsonl"))
        ]
        if not frames:
            return pl.DataFrame(schema=LIVE_FORECASTS_SCHEMA)
        return pl.concat(frames).select(LIVE_FORECASTS_SCHEMA.keys())

    def recorded(self) -> list[tuple[date, int, str]]:
        """The closed days with their counts and hashes."""
        if not self.hashes.exists():
            return []
        lines = self.hashes.read_text().splitlines()[1:]
        found = [line.split(",") for line in lines if line]
        return [(date.fromisoformat(day), int(count), sha) for day, count, sha in found]

    def close(self, today: date) -> list[date]:
        """Record the hash of every day before `today` that is not closed yet; the days closed."""
        recorded = self.recorded()
        previous = recorded[-1][2] if recorded else GENESIS
        last = recorded[-1][0] if recorded else date.min
        waiting = sorted(
            day
            for path in self.folder.glob("*.jsonl")
            if last < (day := date.fromisoformat(path.stem)) < today
        )
        lines = []
        for day in waiting:
            count, previous = self._hash(day, previous)
            lines.append(f"{day.isoformat()},{count},{previous}\n")
        if lines:
            self.hashes.parent.mkdir(parents=True, exist_ok=True)
            start = "" if self.hashes.exists() else f"{HEADER}\n"
            with self.hashes.open("a") as file:
                file.write(start + "".join(lines))
        return waiting

    def _hash(self, day: date, previous: str) -> tuple[int, str]:
        content = self._file(day).read_bytes()
        digest = hashlib.sha256(previous.encode() + b"\n" + content).hexdigest()
        return content.count(b"\n"), digest

    def verify(self) -> int:
        """Check every closed day against its recorded hash; how many forecasts they hold."""
        previous, total = GENESIS, 0
        for day, count, recorded in self.recorded():
            if not self._file(day).exists():
                raise LogChangedError(f"{day}: its file is gone")
            found, previous = self._hash(day, previous)
            if (found, previous) != (count, recorded):
                raise LogChangedError(f"{day}: its file is not the one recorded")
            total += count
        return total


_TEXT_SCHEMA = {
    name: pl.String() if name in ("known_at", "resolved_at", "session") else dtype
    for name, dtype in LIVE_FORECASTS_SCHEMA.items()
}


def _plain(value: object) -> str:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"a {type(value).__name__} in a forecast")


def commit(repository: Path, hashes: Path) -> None:
    """Commit the closed days' hashes if one is not committed yet, and nothing else that may be
    staged."""

    def git(*command: str) -> str:
        done = subprocess.run(
            ["git", "-C", str(repository), *command], check=True, capture_output=True, text=True
        )
        return done.stdout

    path = str(hashes.resolve().relative_to(repository.resolve()))
    if not hashes.exists() or not git("status", "--porcelain", "--", path):
        return
    last = hashes.read_text().splitlines()[-1].split(",")[0]
    git("add", "--", path)
    git("commit", "--quiet", "-m", f"Prospective forecast log to {last}", "--", path)
