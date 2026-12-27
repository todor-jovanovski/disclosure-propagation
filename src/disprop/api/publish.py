"""Publishing the serving database: the results the API reads, in one DuckDB file (ADR-0016).

Each serving table is a query over pipeline tables, run by DuckDB straight from their Parquet
files. The file is built under a temporary name and renamed, so the API never sees it half
written, and it records a Run manifest: the code commit and the digest of every table it read.
Tables keep their Knowledge time columns, since the API answers as of any moment.

The tables that the Research model's steps feed are read as empty, with their steps' schemas, until
their run lands, so the API and the app take their final shape first and the next publish after
the run fills them in; so are the live pipeline's table of filings since the snapshot and the
Context feeds, until they run, and the Predictive track's forecasts.
"""

import fcntl
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import polars as pl

from disprop.forecast.product import IMPACT_FORECASTS_SCHEMA, LIVE_FORECASTS_SCHEMA
from disprop.headlines import COMPANY_HEADLINES_SCHEMA
from disprop.implied_moves import IMPLIED_MOVES_SCHEMA
from disprop.manifest import code_commit
from disprop.network import LINK_EVIDENCE_SCHEMA
from disprop.sources.alpaca import NEWS_SCHEMA
from disprop.steps.cards import SHOCK_CARDS_SCHEMA
from disprop.steps.classification import CLASSES_SCHEMA
from disprop.steps.context_feeds import UPCOMING_SCHEMA
from disprop.steps.coverage import DELISTING_FORMS, DEREGISTRATION_FORMS
from disprop.steps.disclosures import SIX_K_FORMS
from disprop.steps.events import event_disclosures
from disprop.steps.figures import GUIDANCE_SCHEMA, RELEASE_KINDS_SCHEMA, REPORTED_FIGURES_SCHEMA
from disprop.steps.links import UNNAMED_SCHEMA
from disprop.steps.live import LIVE_FILINGS_SCHEMA
from disprop.steps.resolution import RESOLVED_SCHEMA
from disprop.steps.statements import SHOCK_STATEMENTS_SCHEMA, UNMASKED_QUOTES_SCHEMA
from disprop.tables import Tables

# Raised whenever the serving tables change shape, so the API refuses a file it cannot read.
SERVING_VERSION = 4

# The pipeline tables that the Research model's steps feed, with their steps' schemas.
MODEL_TABLES: dict[str, dict[str, pl.DataType]] = {
    "disclosure_classes": CLASSES_SCHEMA,
    "resolved_link_records": RESOLVED_SCHEMA,
    "link_evidence": LINK_EVIDENCE_SCHEMA,
    "unnamed_dependencies": UNNAMED_SCHEMA,
    "shock_statements": SHOCK_STATEMENTS_SCHEMA,
    "unmasked_quotes": UNMASKED_QUOTES_SCHEMA,
    "shock_cards": SHOCK_CARDS_SCHEMA,
    "release_kinds": RELEASE_KINDS_SCHEMA,
    "reported_figures": REPORTED_FIGURES_SCHEMA,
    "guidance": GUIDANCE_SCHEMA,
}
# The tables read as empty until their steps run: the model steps', the live pipeline's, the
# Context feeds' and the forecasts'.
EMPTY_UNTIL_RUN: dict[str, dict[str, pl.DataType]] = {
    **MODEL_TABLES,
    "live_filings": LIVE_FILINGS_SCHEMA,
    "headlines": NEWS_SCHEMA,
    "company_headlines": COMPANY_HEADLINES_SCHEMA,
    "earnings_dates": UPCOMING_SCHEMA,
    "option_moves": IMPLIED_MOVES_SCHEMA,
    "impact_forecasts": IMPACT_FORECASTS_SCHEMA,
    "live_forecasts": LIVE_FORECASTS_SCHEMA,
}


@dataclass(frozen=True)
class ServingTable:
    """A table of the serving database: a query whose `{dataset}` placeholders read the named
    pipeline tables, or a function that builds it from them where the pipeline's own Python
    logic is needed."""

    name: str
    inputs: tuple[str, ...]
    query: str = ""
    build: Callable[[Tables], pl.DataFrame] | None = None


def _read(tables: Tables, dataset: str) -> pl.DataFrame:
    """A pipeline table, or one of `EMPTY_UNTIL_RUN` as empty until its step runs."""
    if tables.partitions(dataset) or dataset not in EMPTY_UNTIL_RUN:
        return tables.read(dataset)
    return pl.DataFrame(schema=EMPTY_UNTIL_RUN[dataset])


def _event_disclosures(tables: Tables) -> pl.DataFrame:
    """The disclosures that are Events on their own, timed as the pipeline times them: 8-Ks with
    an Event item, those whose only one is 5.02 once classified as a CEO or CFO change, and 6-Ks
    once classified as releases of results or guidance. An earnings 8-K that a corpus screened is
    timed from the release date its text states, any other from SEC's metadata."""
    filings = tables.read("event_filings")
    classes = _read(tables, "disclosure_classes").select("accession", "is_event")
    classified = classes.get_column("accession").implode()
    screens = tables.read("disclosure_screens").filter(
        ~pl.col("form").is_in(SIX_K_FORMS) | pl.col("accession").is_in(classified)
    )
    six_ks = screens.filter(pl.col("form").is_in(SIX_K_FORMS))
    timed = event_disclosures(
        filings.filter(~pl.col("needs_classification") | pl.col("accession").is_in(classified)),
        screens.select("cik", "accession", "form", "accepted_at", "stated_date"),
        classes,
        tables.read("sessions"),
    )
    # Co-registrants file one accession under each of their CIKs.
    forms = pl.concat(
        [
            filings.select("cik", "accession", pl.lit("8-K").alias("form"), "items"),
            six_ks.select(
                "cik", "accession", "form", pl.lit([], pl.List(pl.String)).alias("items")
            ),
        ]
    )
    return timed.join(forms, on=["cik", "accession"]).sort("cik", "accepted_at", "accession")


def _link_reports(tables: Tables) -> pl.DataFrame:
    """The annual reports read for Links, which renew Links or end them by their silence."""
    read_reports = tables.partitions("resolved_link_records")
    return (
        tables.read("annual_reports")
        .filter(pl.col("accession").is_in(read_reports))
        .select("cik", "accession", "accepted_at")
        .unique()
        .sort("cik", "accepted_at")
    )


def _card_reads(tables: Tables) -> pl.DataFrame:
    """The disclosures read for their Shock card, for Shock statements or Reported figures, with
    or without any found."""
    read_disclosures = set(tables.partitions("shock_statements"))
    read_disclosures |= set(tables.partitions("reported_figures"))
    return pl.DataFrame({"accession": sorted(read_disclosures)}, schema={"accession": pl.String})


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
    # disclosures as known at its moment.
    ServingTable(
        "event_disclosures",
        ("event_filings", "disclosure_classes", "disclosure_screens", "sessions"),
        build=_event_disclosures,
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
    # Each annual report's evidence of a Link, known at the report's acceptance, its percentages
    # as fractions, as the API states every share. The API computes
    # the Validity periods open at its moment from the evidence, reports and delistings known
    # then, since a delisting is only confirmed by a deregistration that may come months later.
    ServingTable(
        "link_evidence",
        ("link_evidence",),
        """
        SELECT link_id, link_type, a_cik, a_external, b_cik, b_external, discloser, accession,
            accepted_at, quotes, flow, revenue_share / 100 AS revenue_share, supplier_dependency,
            customer_dependency, specificity, prominence
        FROM {link_evidence} ORDER BY link_id, accepted_at
        """,
    ),
    ServingTable("link_reports", ("annual_reports", "resolved_link_records"), build=_link_reports),
    ServingTable(
        "delisting_filings",
        ("filings", "live_filings"),
        f"""
        SELECT cik, form, accepted_at FROM (
            SELECT cik, accession, form, accepted_at FROM {{filings}}
            UNION SELECT cik, accession, form, accepted_at FROM {{live_filings}}
        )
        WHERE form IN ({", ".join(f"'{form}'" for form in DELISTING_FORMS + DEREGISTRATION_FORMS)})
        ORDER BY cik, accepted_at
        """,
    ),
    # The filings since the last bulk file, with when the system read each and what listed it: the
    # live system's own record, for its alerts.
    ServingTable(
        "live_filings",
        ("live_filings",),
        """
        SELECT cik, accession, form, accepted_at, detected_at, via FROM {live_filings}
        ORDER BY accepted_at
        """,
    ),
    # The headlines about each company, a Context feed, known when they were published.
    ServingTable(
        "headlines",
        ("company_headlines", "headlines"),
        """
        SELECT about.cik, about.created_at, news.headline, news.summary, news.url, news.source
        FROM {company_headlines} AS about JOIN {headlines} AS news ON news.id = about.id
        ORDER BY about.cik, about.created_at
        """,
    ),
    # Expected releases with consensus and Implied moves, Context feeds, known when fetched.
    ServingTable(
        "earnings_dates",
        ("earnings_dates",),
        """
        SELECT cik, release_date, time_of_day, eps_estimate, revenue_estimate, feed, known_at
        FROM {earnings_dates} ORDER BY cik, known_at
        """,
    ),
    ServingTable(
        "option_moves",
        ("option_moves",),
        """
        SELECT cik, release_date, expiry, implied_move, known_at FROM {option_moves}
        ORDER BY cik, known_at
        """,
    ),
    # How many Baseline ranges held, known at the close of the session they resolved at.
    ServingTable(
        "baseline_coverage",
        ("baseline_coverage",),
        """
        SELECT resolved, horizon, coverage, size_group, ranges, covered FROM {baseline_coverage}
        ORDER BY resolved
        """,
    ),
    # The Predictive track's forecasts: the evaluated years', and the live ones the Prospective
    # forecast log holds, each known when made and its outcome when resolved.
    ServingTable(
        "forecasts",
        ("impact_forecasts", "live_forecasts"),
        f"""
        SELECT {", ".join(IMPACT_FORECASTS_SCHEMA)}, false AS live FROM {{impact_forecasts}}
        UNION ALL
        SELECT {", ".join(IMPACT_FORECASTS_SCHEMA)}, true AS live FROM {{live_forecasts}}
        ORDER BY event_id, known_at
        """,
    ),
    ServingTable(
        "sic_history",
        ("sic_history",),
        "SELECT cik, known_at, sic FROM {sic_history} ORDER BY cik, known_at",
    ),
    # How the reports that name an External entity spell it, known at each report's acceptance.
    ServingTable(
        "external_names",
        ("resolved_link_records",),
        """
        SELECT counterparty_key AS key, accepted_at, min(counterparty) AS name
        FROM {resolved_link_records} WHERE counterparty_cik IS NULL
        GROUP BY counterparty_key, accepted_at ORDER BY key, accepted_at
        """,
    ),
    ServingTable(
        "unnamed_dependencies",
        ("unnamed_dependencies",),
        """
        SELECT cik, accession, accepted_at, passage, role, label, share / 100 AS share, share_of,
            quote
        FROM {unnamed_dependencies} WHERE quote_verified ORDER BY cik, accepted_at, passage
        """,
    ),
    ServingTable("card_reads", ("shock_statements", "reported_figures"), build=_card_reads),
    # Each verified Shock statement, known at its disclosure's acceptance, with its quote as filed.
    # Novelty compares an Event's statements together, so it is known once the last disclosure
    # with statements of its Event is.
    ServingTable(
        "statements",
        ("shock_cards", "unmasked_quotes"),
        """
        SELECT cards.accession, cards.accepted_at, cards.statement, cards.channel, cards.subject,
            cards.quantity_direction, cards.tone, cards.scope, cards.timing, cards.magnitude,
            cards.stated_change, cards.control_subtype, cards.novelty,
            max(cards.accepted_at) OVER (PARTITION BY cards.event_id) AS novelty_known_at,
            cards.quote AS masked_quote, quotes.quote, quotes.names, cards.counterparties
        FROM {shock_cards} AS cards
        LEFT JOIN {unmasked_quotes} AS quotes USING (accession, statement)
        ORDER BY cards.accession, cards.statement
        """,
    ),
    ServingTable(
        "release_kinds",
        ("release_kinds",),
        """
        SELECT accession, accepted_at, release_kind FROM {release_kinds} WHERE kind_verified
        ORDER BY accession
        """,
    ),
    ServingTable(
        "reported_figures",
        ("reported_figures",),
        """
        SELECT accession, accepted_at, item, period, period_end, value_text, value, scale, currency
        FROM {reported_figures} WHERE quote_verified AND value_found
        ORDER BY accession, item, period_end
        """,
    ),
    ServingTable(
        "guidance",
        ("guidance",),
        """
        SELECT accession, accepted_at, item, label, horizon, horizon_end, status, low_text,
            high_text, low, high, scale, currency, percent
        FROM {guidance} WHERE quote_verified AND values_found
        ORDER BY accession, item, horizon_end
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
    with _publishing(target):
        # Left behind by a publish that was killed.
        _remove(temporary)
        try:
            with duckdb.connect(str(temporary)) as con:
                con.execute("SET TimeZone = 'UTC'")
                rows = {table.name: _create(con, tables, table) for table in serving_tables}
                changed = [name for name in inputs if tables.digest(name) != digests[name]]
                if changed:
                    raise InputChangedError(f"changed while publishing: {', '.join(changed)}")
                _write_manifest(con, tables, digests)
                con.execute("CHECKPOINT")
        except BaseException:
            _remove(temporary)
            raise
        temporary.replace(target)
    return Published(target, rows, time.monotonic() - started)


@contextmanager
def _publishing(target: Path) -> Iterator[None]:
    """One publish of a target at a time, as by the live loop and `disprop api publish`: a second
    would remove the first's file while it is built, and the first would then publish the
    second's, half built."""
    with target.with_name(f"{target.name}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _create(con: duckdb.DuckDBPyConnection, tables: Tables, table: ServingTable) -> int:
    """Create a serving table and count its rows."""
    if table.build is not None:
        con.register("built", table.build(tables))
        con.execute(f"CREATE TABLE {table.name} AS SELECT * FROM built")
        con.unregister("built")
    else:
        sources = {dataset: _scan(con, tables, dataset) for dataset in table.inputs}
        con.execute(f"CREATE TABLE {table.name} AS {table.query.format(**sources)}")
    [(count,)] = con.execute(f"SELECT count(*) FROM {table.name}").fetchall()
    return count


def _remove(database: Path) -> None:
    """Remove a DuckDB file and its write-ahead log."""
    database.unlink(missing_ok=True)
    database.with_name(f"{database.name}.wal").unlink(missing_ok=True)


def _scan(con: duckdb.DuckDBPyConnection, tables: Tables, dataset: str) -> str:
    if tables.partitions(dataset):
        return "read_parquet('{}')".format(tables.glob(dataset).replace("'", "''"))
    if dataset not in EMPTY_UNTIL_RUN:
        raise FileNotFoundError(f"dataset {dataset!r} has no partitions")
    empty = f"empty_{dataset}"
    con.register(empty, _read(tables, dataset))
    return empty


def _write_manifest(
    con: duckdb.DuckDBPyConnection, tables: Tables, digests: dict[str, str]
) -> None:
    commit, dirty = code_commit()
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
