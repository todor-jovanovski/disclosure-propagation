"""A small pipeline store for the API's tests: three companies over 2021-2022.

Alpha (cik 1) reports each quarter and holds a full history; the morning after its July 2022
release it files exit costs, which join the release's Event. Beta (cik 2) is renamed and changes its
ticker on 1 June 2022, files a Material Event, and an officer change that still awaits
classification. Gamma (cik 3) lists on 1 March 2022, so its history is short.
"""

from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import polars as pl

from disprop.steps.events import EVENT_FILINGS_SCHEMA
from disprop.tables import Tables

FIRST, LAST = date(2021, 1, 4), date(2022, 12, 30)
# The exchange calendar runs a year past the prices, as the real one does.
CALENDAR_END = date(2023, 12, 29)
GAMMA_LISTED = date(2022, 3, 1)
BETA_RENAMED = date(2022, 6, 1)
SIGMA = 0.02
MULTIPLIERS = {"q80_1d": 1.2, "q95_1d": 1.9, "q80_5d": 1.25, "q95_5d": 2.0}
ALPHA_EXIT_COSTS = "0000000001-90"
BETA_EXIT_COSTS = "0000000002-90"
BETA_OFFICER_CHANGE = "0000000002-91"


def sessions(last: date = LAST) -> list[date]:
    days = (FIRST + timedelta(days=offset) for offset in range((last - FIRST).days + 1))
    return [day for day in days if day.weekday() < 5]


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), UTC)


def close_at(day: date) -> datetime:
    return at(day, 21)


def next_session(day: date) -> date:
    return next(session for session in sessions() if session > day)


def _sessions() -> pl.DataFrame:
    days = sessions(CALENDAR_END)
    return pl.DataFrame(
        {
            "session": days,
            "open_at": [at(day, 14, 30) for day in days],
            "close_at": [close_at(day) for day in days],
        }
    )


def _symbol(cik: int, day: date) -> str:
    if cik == 2:
        return "OBT" if day < BETA_RENAMED else "BET"
    return {1: "ALP", 3: "GAM"}[cik]


def _universe() -> pl.DataFrame:
    rows = []
    for cik in (1, 2, 3):
        generator = np.random.default_rng(cik)
        days = [day for day in sessions() if cik != 3 or day >= GAMMA_LISTED]
        returns = generator.normal(0, SIGMA, len(days))
        close = 50.0 * np.cumprod(1 + returns)
        for index, day in enumerate(days):
            rows.append(
                {
                    "session": day,
                    "cik": cik,
                    "security": f"s{cik}",
                    "symbol": _symbol(cik, day),
                    "close": float(close[index]),
                    "ret": None if index == 0 else float(returns[index]),
                    "market_cap": float(close[index]) * 1e8 * cik,
                    "sic": "3674",
                    "in_universe": True,
                }
            )
    return pl.DataFrame(rows)


def _baseline_ranges(universe: pl.DataFrame) -> pl.DataFrame:
    return universe.select(
        "cik",
        "session",
        "security",
        pl.lit(SIGMA).alias("sigma"),
        pl.lit(2, pl.Int8).alias("size_group"),
        *(pl.lit(value).alias(name) for name, value in MULTIPLIERS.items()),
    )


def _filing(
    cik: int,
    accession: str,
    accepted_at: datetime,
    *,
    event_class: str = "earnings",
    material_kinds: tuple[str, ...] = (),
    needs_classification: bool = False,
) -> dict[str, object]:
    day = accepted_at.date()
    day0 = day if accepted_at < close_at(day) else next_session(day)
    return {
        "cik": cik,
        "accession": accession,
        "event_class": event_class,
        "material_kinds": list(material_kinds),
        "needs_classification": needs_classification,
        "items": ["2.02"] if event_class == "earnings" else ["2.05"],
        "accepted_at": accepted_at,
        "event_date": day,
        "filing_lag": 0,
        "day0": day0,
        "day0_basis": "acceptance",
        "window_end": day0,
    }


def earnings_dates(cik: int) -> list[date]:
    """Each company's quarterly releases: Alpha late in the month after the quarter, Beta mid."""
    day = 27 if cik == 1 else 14
    return [date(year, month, day) for year in (2021, 2022) for month in (1, 4, 7, 10)]


def _event_filings() -> pl.DataFrame:
    rows = []
    for cik in (1, 2):
        for number, day in enumerate(earnings_dates(cik)):
            released = day if day.weekday() < 5 else day - timedelta(days=day.weekday() - 4)
            rows.append(_filing(cik, f"000000000{cik}-{number:02d}", at(released, 21, 5)))
    rows.append(
        _filing(
            1,
            ALPHA_EXIT_COSTS,
            at(date(2022, 7, 28), 12),
            event_class="material",
            material_kinds=("exit_costs",),
        )
    )
    rows.append(
        _filing(
            2,
            BETA_EXIT_COSTS,
            at(date(2022, 9, 15), 12),
            event_class="material",
            material_kinds=("exit_costs",),
        )
    )
    rows.append(
        _filing(
            2,
            BETA_OFFICER_CHANGE,
            at(date(2022, 9, 20), 12),
            event_class="material",
            material_kinds=("officer_change",),
            needs_classification=True,
        )
    )
    return pl.DataFrame(rows, schema=EVENT_FILINGS_SCHEMA)


def _aliases() -> pl.DataFrame:
    start = at(date(2010, 1, 1), 0)
    renamed = at(BETA_RENAMED, 0)
    rows = [
        (1, "Alpha Corp", "name", start, None),
        (1, "ALP", "ticker", start, None),
        (2, "Old Beta Inc", "name", start, renamed),
        (2, "Beta Inc", "name", renamed, None),
        (3, "Gamma Holdings", "name", at(date(2022, 2, 1), 0), None),
    ]
    return pl.DataFrame(
        [
            {
                "cik": cik,
                "name": name,
                "key": name.lower(),
                "kind": kind,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "known_at": valid_from,
            }
            for cik, name, kind, valid_from, valid_to in rows
        ],
        schema={
            "cik": pl.Int64,
            "name": pl.String,
            "key": pl.String,
            "kind": pl.String,
            "valid_from": pl.Datetime("us", "UTC"),
            "valid_to": pl.Datetime("us", "UTC"),
            "known_at": pl.Datetime("us", "UTC"),
        },
    )


def _correlation_partners() -> pl.DataFrame:
    rows = [
        (1, date(2021, 6, 1), 2, 1, 0.6),
        (1, date(2021, 6, 1), 3, 2, 0.4),
        (1, date(2022, 6, 1), 3, 1, 0.7),
        (2, date(2022, 6, 1), 1, 1, 0.5),
    ]
    return pl.DataFrame(
        rows, schema=["cik", "as_of", "partner", "rank", "correlation"], orient="row"
    ).with_columns(pl.col("rank").cast(pl.Int32))


def build(root: Path) -> Tables:
    """Write the store under `root` and return it."""
    tables = Tables(root)
    universe = _universe()
    frames = {
        "sessions": _sessions(),
        "universe": universe,
        "baseline_ranges": _baseline_ranges(universe),
        "event_filings": _event_filings(),
        "aliases": _aliases(),
        "sic_descriptions": pl.DataFrame({"sic": ["3674"], "description": ["Semiconductors"]}),
        "correlation_partners": _correlation_partners(),
    }
    for dataset, frame in frames.items():
        tables.write(dataset, "all", frame, fingerprint="test")
    return tables
