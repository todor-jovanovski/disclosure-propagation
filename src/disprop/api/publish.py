"""Publishing the serving database: the results the API reads, in one DuckDB file (ADR-0016).

Each serving table is a query over pipeline tables, run by DuckDB straight from their Parquet
files. The file is built under a temporary name and renamed, so the API never sees it half
written, and it records a Run manifest: the code commit and the digest of every table it read.
Tables keep their Knowledge time columns, since the API answers as of any moment.
"""

import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from disprop.tables import Tables

# Raised whenever the serving tables change shape, so the API refuses a file it cannot read.
SERVING_VERSION = 1
REPOSITORY = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class ServingTable:
    """A table of the serving database: a query whose `{dataset}` placeholders read the named
    pipeline tables."""

    name: str
    inputs: tuple[str, ...]
    query: str


SERVING_TABLES = (
    ServingTable(
        "sessions",
        ("sessions",),
        "SELECT session, open_at, close_at FROM {sessions} ORDER BY session",
    ),
    ServingTable(
        "names",
        ("aliases",),
        """
        SELECT cik, name, valid_from, valid_to, known_at FROM {aliases}
        WHERE kind = 'name' ORDER BY cik, known_at
        """,
    ),
    ServingTable(
        "industries",
        ("sic_descriptions",),
        "SELECT sic, description FROM {sic_descriptions} ORDER BY sic",
    ),
    # Each session's price, Universe membership and Baseline range inputs, known at its close.
    ServingTable(
        "prices",
        ("universe", "baseline_ranges"),
        """
        SELECT u.cik, u.session, u.security, u.symbol, u.close, u.ret, u.market_cap, u.sic,
            u.in_universe, b.sigma, b.size_group, b.q80_1d, b.q95_1d, b.q80_5d, b.q95_5d
        FROM {universe} AS u
        LEFT JOIN {baseline_ranges} AS b ON b.cik = u.cik AND b.session = u.session
        ORDER BY u.cik, u.session
        """,
    ),
    # The disclosures that are Events on their own, known at acceptance; the API merges a Source's
    # disclosures as known at its moment. 8-Ks whose only Event item is 5.02 wait for the CEO or
    # CFO classification.
    ServingTable(
        "event_disclosures",
        ("event_filings",),
        """
        SELECT cik, accession, event_class, material_kinds, items, accepted_at, event_date,
            filing_lag, day0, day0_basis, window_end
        FROM {event_filings} WHERE NOT needs_classification
        ORDER BY cik, accepted_at, accession
        """,
    ),
    # Every Event filing's Announcement window, known at acceptance, including officer changes
    # awaiting classification: the days a portfolio's Baseline range is calibrated without, the
    # same days the companies' own ranges leave out.
    ServingTable(
        "event_windows",
        ("event_filings",),
        """
        SELECT cik, accepted_at, day0, window_end FROM {event_filings}
        ORDER BY cik, accepted_at
        """,
    ),
    # The return-correlation baseline network, known at the close of each `as_of` session.
    ServingTable(
        "correlation_partners",
        ("correlation_partners",),
        """
        SELECT cik, as_of, partner, rank, correlation FROM {correlation_partners}
        ORDER BY cik, as_of, rank
        """,
    ),
)


@dataclass(frozen=True)
class Published:
    path: Path
    rows: dict[str, int]
    seconds: float


class InputChangedError(RuntimeError):
    pass


def publish(
    tables: Tables, target: Path, serving_tables: Sequence[ServingTable] = SERVING_TABLES
) -> Published:
    """Build the serving database from the pipeline's tables and replace `target` with it."""
    started = time.monotonic()
    inputs = sorted({dataset for table in serving_tables for dataset in table.inputs})
    digests = {dataset: tables.digest(dataset) for dataset in inputs}
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f"{target.name}.tmp")
    _remove(temporary)
    try:
        with duckdb.connect(str(temporary)) as con:
            con.execute("SET TimeZone = 'UTC'")
            rows = {table.name: _create(con, tables, table) for table in serving_tables}
            changed = [dataset for dataset in inputs if tables.digest(dataset) != digests[dataset]]
            if changed:
                raise InputChangedError(f"changed while publishing: {', '.join(changed)}")
            _write_manifest(con, tables, digests)
            con.execute("CHECKPOINT")
    except BaseException:
        _remove(temporary)
        raise
    temporary.replace(target)
    return Published(target, rows, time.monotonic() - started)


def _create(con: duckdb.DuckDBPyConnection, tables: Tables, table: ServingTable) -> int:
    """Create a serving table and count its rows."""
    sources = {dataset: _scan(tables, dataset) for dataset in table.inputs}
    con.execute(f"CREATE TABLE {table.name} AS {table.query.format(**sources)}")
    count = con.execute(f"SELECT count(*) FROM {table.name}").fetchone()
    return count[0] if count else 0


def _remove(database: Path) -> None:
    """Remove a DuckDB file and its write-ahead log."""
    database.unlink(missing_ok=True)
    database.with_name(f"{database.name}.wal").unlink(missing_ok=True)


def _scan(tables: Tables, dataset: str) -> str:
    if not tables.partitions(dataset):
        raise FileNotFoundError(f"dataset {dataset!r} has no partitions")
    return "read_parquet('{}')".format(tables.glob(dataset).replace("'", "''"))


def _write_manifest(
    con: duckdb.DuckDBPyConnection, tables: Tables, digests: dict[str, str]
) -> None:
    commit, dirty = _code_commit()
    con.execute(
        """
        CREATE TABLE run (
            serving_version INTEGER, published_at TIMESTAMPTZ, code_commit VARCHAR,
            code_dirty BOOLEAN
        )
        """
    )
    con.execute(
        "INSERT INTO run VALUES (?, ?, ?, ?)",
        [SERVING_VERSION, datetime.now(UTC), commit, dirty],
    )
    con.execute("CREATE TABLE inputs (dataset VARCHAR, digest VARCHAR, partitions INTEGER)")
    con.executemany(
        "INSERT INTO inputs VALUES (?, ?, ?)",
        [[dataset, digest, len(tables.partitions(dataset))] for dataset, digest in digests.items()],
    )


def _code_commit() -> tuple[str | None, bool]:
    """The checked-out commit and whether tracked files differ from it, if this is a checkout."""

    def git(*arguments: str) -> str:
        return subprocess.run(
            ["git", *arguments], cwd=REPOSITORY, capture_output=True, text=True, check=True
        ).stdout.strip()

    try:
        return git("rev-parse", "HEAD"), bool(git("status", "--porcelain", "--untracked-files=no"))
    except (OSError, subprocess.CalledProcessError):
        return None, False
