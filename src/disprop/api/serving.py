"""Reading the serving database as of a moment.

Every read filters on Knowledge time: a session's prices are known at its close, a disclosure at its
acceptance, a name from when it was known and valid, and the return-correlation partners at the
close of the session they were measured on. Sessions themselves are the exchange calendar, known in
advance. A Source's Events are merged from its disclosures known at the moment, so a disclosure that
joins an Event later never shows in an earlier view of it.

The model steps' outputs are known at the acceptance of what they read: Link evidence at its
annual report's, Shock statements, Release kinds and Reported figures at their disclosure's. Links'
Validity periods are computed from the evidence, reports and delistings known at the moment, and a
statement's Novelty, judged with the rest of its Event, is known once the Event's last disclosure
with statements is.
"""

import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import duckdb
import polars as pl

from disprop.api import models
from disprop.api.publish import SERVING_VERSION
from disprop.network import RENEWAL_MONTHS, add_months
from disprop.steps.events import merge_events
from disprop.steps.network import links_known_at

EDGAR_ARCHIVES = "https://www.sec.gov/Archives/edgar/data"

# Names known and valid at `$moment`.
_NAMES = """
    SELECT cik, arg_max(name, valid_from) AS name FROM names
    WHERE known_at <= $moment AND valid_from <= $moment
        AND (valid_to IS NULL OR valid_to > $moment)
    GROUP BY cik
"""


class ServingUnavailableError(RuntimeError):
    pass


# How long a republished file waits for the views still reading the one it replaces.
DRAIN_SECONDS = 5.0


class Serving:
    """The published serving database, reopened whenever a new file replaces it.

    DuckDB keeps one database instance per path in a process, and a connection to a path whose
    instance is still open gets that instance, the replaced file's; so the old connection closes
    before the new one opens, once the views reading it are done or `DRAIN_SECONDS` have passed.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Condition()
        self._connection: duckdb.DuckDBPyConnection | None = None
        self._identity: tuple[int, int] | None = None
        self._sessions = pl.DataFrame()
        self._views = 0

    def view(self, as_of: datetime | None = None) -> "View":
        """The data as known at `as_of`, by default now; close it when done."""
        moment = datetime.now(UTC) if as_of is None else aware(as_of)
        with self._lock:
            connection, sessions = self._open()
            cursor = connection.cursor()
            self._views += 1
        try:
            cursor.execute("SET TimeZone = 'UTC'")
            return View(cursor, sessions, moment, self._release)
        except BaseException:
            cursor.close()
            self._release()
            raise

    def _release(self) -> None:
        with self._lock:
            self._views -= 1
            self._lock.notify_all()

    def _open(self) -> tuple[duckdb.DuckDBPyConnection, pl.DataFrame]:
        """The connection to the current file; called with the lock held."""
        try:
            status = self._path.stat()
        except FileNotFoundError:
            raise ServingUnavailableError(
                "the serving database is not published: run `disprop api publish`"
            ) from None
        identity = (status.st_ino, status.st_mtime_ns)
        if self._connection is not None and identity != self._identity:
            # Another thread may reopen it meanwhile.
            self._lock.wait_for(
                lambda: self._views == 0 or self._identity == identity, DRAIN_SECONDS
            )
        if self._connection is None or identity != self._identity:
            if self._connection is not None:
                self._connection.close()
                self._connection = None
            connection = duckdb.connect(str(self._path), read_only=True)
            _check_version(connection)
            connection.execute("SET TimeZone = 'UTC'")
            self._sessions = connection.sql(
                """
                SELECT session, open_at, close_at,
                    session IN (SELECT DISTINCT session FROM prices) AS priced
                FROM sessions ORDER BY session
                """
            ).pl()
            self._connection, self._identity = connection, identity
        return self._connection, self._sessions


def _check_version(connection: duckdb.DuckDBPyConnection) -> None:
    row = connection.execute("SELECT serving_version FROM run").fetchone()
    if row is None or row[0] != SERVING_VERSION:
        connection.close()
        raise ServingUnavailableError(
            "the serving database was published by another version: run `disprop api publish`"
        )


def aware(moment: datetime) -> datetime:
    """The moment in UTC, reading one without a zone as UTC."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


class View:
    """The serving database as known at one moment."""

    def __init__(
        self,
        cursor: duckdb.DuckDBPyConnection,
        sessions: pl.DataFrame,
        moment: datetime,
        release: Callable[[], None],
    ) -> None:
        self.cursor = cursor
        self.sessions = sessions
        self.moment = moment
        self._release: Callable[[], None] | None = release
        priced = sessions.filter(pl.col("close_at") <= moment, pl.col("priced"))
        self._closed = priced.get_column("session")
        # The latest session closed at the moment that the published prices reach: the one whose
        # prices are known, which lags the calendar until the data is updated.
        self.session: date | None = self._closed[-1] if self._closed.len() else None

    def close(self) -> None:
        """Let the database be replaced by a newer publish; the view reads nothing after."""
        try:
            self.cursor.close()
        finally:
            if self._release is not None:
                self._release, release = None, self._release
                release()

    def rows(self, query: str, parameters: Mapping[str, Any]) -> list[tuple[Any, ...]]:
        return self.cursor.execute(query, dict(parameters)).fetchall()

    def frame(self, query: str, parameters: Mapping[str, Any]) -> pl.DataFrame:
        return self.cursor.sql(query, params=dict(parameters)).pl()

    def latest_sessions_from(self, count: int) -> date | None:
        """The first of the latest `count` closed sessions with prices."""
        if not self._closed.len():
            return None
        return self._closed[max(self._closed.len() - count, 0)]

    def sessions_after(self, count: int) -> list[date]:
        """The next `count` sessions after the latest closed one."""
        upcoming = self.sessions.filter(pl.col("close_at") > self.moment)
        return upcoming.head(count).get_column("session").to_list()

    def session_on_or_after(self, day: date) -> date | None:
        later = self.sessions.filter(pl.col("session") >= day).get_column("session")
        return later[0] if later.len() else None

    def companies(self, ciks: Sequence[int]) -> dict[int, models.Company]:
        """Companies with their latest ticker and their name, as of the moment."""
        if not ciks:
            return {}
        rows = self.rows(
            f"""
            WITH symbols AS (
                SELECT cik, arg_max(symbol, session) AS symbol FROM prices
                WHERE cik IN (SELECT unnest($ciks::BIGINT[])) AND session <= $session GROUP BY cik
            ),
            named AS ({_NAMES})
            SELECT wanted.cik, symbols.symbol, named.name
            FROM (SELECT unnest($ciks::BIGINT[]) AS cik) AS wanted
            LEFT JOIN symbols USING (cik) LEFT JOIN named USING (cik)
            """,
            {"ciks": list(ciks), "session": self.session, "moment": self.moment},
        )
        return {
            cik: models.Company(cik=cik, symbol=symbol, name=name) for cik, symbol, name in rows
        }

    def search(self, query: str, limit: int) -> list[models.Company]:
        """Companies listed at the latest session whose ticker starts with the query or whose name
        contains it: exact tickers first, then other tickers, then names that start with it, each
        by market value."""
        rows = self.rows(
            f"""
            WITH listed AS (SELECT cik, symbol, market_cap FROM prices WHERE session = $session),
            named AS ({_NAMES})
            SELECT listed.cik, listed.symbol, named.name
            FROM listed LEFT JOIN named USING (cik)
            WHERE starts_with(upper(listed.symbol), upper($query))
                OR contains(lower(named.name), lower($query))
            ORDER BY upper(listed.symbol) = upper($query) DESC,
                starts_with(upper(listed.symbol), upper($query)) DESC,
                starts_with(lower(named.name), lower($query)) DESC,
                listed.market_cap DESC NULLS LAST, listed.symbol
            LIMIT $limit
            """,
            {"session": self.session, "moment": self.moment, "query": query, "limit": limit},
        )
        return [models.Company(cik=cik, symbol=symbol, name=name) for cik, symbol, name in rows]

    def prices(self, ciks: Sequence[int]) -> pl.DataFrame:
        """Each company's row of the latest closed session, if it traded then."""
        return self.frame(
            """
            SELECT cik, session, close, sigma, size_group, q80_1d, q95_1d, q80_5d, q95_5d
            FROM prices
            WHERE cik IN (SELECT unnest($ciks::BIGINT[])) AND session = $session
            """,
            {"ciks": list(ciks), "session": self.session},
        )

    def price_history(self, ciks: Sequence[int], first: date) -> pl.DataFrame:
        """The companies' closes and total returns from `first` through the latest closed
        session."""
        return self.frame(
            """
            SELECT cik, session, close, ret FROM prices
            WHERE cik IN (SELECT unnest($ciks::BIGINT[]))
                AND session >= $first AND session <= $session
            ORDER BY cik, session
            """,
            {"ciks": list(ciks), "first": first, "session": self.session},
        )

    def event_windows(self, ciks: Sequence[int]) -> pl.DataFrame:
        """The Announcement windows of the companies' Event filings known at the moment."""
        return self.frame(
            """
            SELECT cik, day0, window_end FROM event_windows
            WHERE cik IN (SELECT unnest($ciks::BIGINT[])) AND accepted_at <= $moment
            """,
            {"ciks": list(ciks), "moment": self.moment},
        )

    def disclosures(self, ciks: Sequence[int], since: datetime | None = None) -> pl.DataFrame:
        """The companies' disclosures that are Events on their own, known at the moment and,
        with `since`, accepted after it."""
        return self.frame(
            """
            SELECT * FROM event_disclosures
            WHERE cik IN (SELECT unnest($ciks::BIGINT[])) AND accepted_at <= $moment
                AND ($since IS NULL OR accepted_at > $since)
            ORDER BY cik, accepted_at, accession
            """,
            {"ciks": list(ciks), "moment": self.moment, "since": since},
        )

    def source_of(self, accession: str) -> int | None:
        """The company that filed a disclosure known at the moment."""
        rows = self.rows(
            """
            SELECT cik FROM event_disclosures
            WHERE accession = $accession AND accepted_at <= $moment
            """,
            {"accession": accession, "moment": self.moment},
        )
        return rows[0][0] if rows else None

    def events(self, ciks: Sequence[int]) -> list[models.Event]:
        """The companies' Events as known at the moment, latest first."""
        disclosures = self.disclosures(ciks)
        if disclosures.is_empty():
            return []
        merged = merge_events(disclosures, self.sessions.select("session"))
        companies = self.companies(sorted(set(merged.get_column("cik").to_list())))
        by_accession = {row["accession"]: row for row in disclosures.iter_rows(named=True)}
        events = [
            models.Event(
                event_id=row["event_id"],
                company=companies[row["cik"]],
                event_class=row["event_class"],
                material_kinds=row["material_kinds"],
                event_date=row["event_date"],
                day0=row["day0"],
                window_end=row["window_end"],
                first_accepted_at=row["first_accepted_at"],
                disclosures=[
                    _disclosure(by_accession[accession]) for accession in row["accessions"]
                ],
            )
            for row in merged.iter_rows(named=True)
        ]
        return sorted(events, key=lambda event: event.first_accepted_at, reverse=True)

    def partners(self, cik: int, limit: int) -> list[models.Partner]:
        """The companies whose returns moved most with the company's, as last measured, among
        those that traded at the latest session."""
        rows = self.rows(
            """
            SELECT partners.partner, partners.correlation, partners.as_of
            FROM correlation_partners AS partners
            JOIN prices ON prices.cik = partners.partner AND prices.session = $session
            WHERE partners.cik = $cik AND partners.as_of = (
                SELECT max(as_of) FROM correlation_partners WHERE cik = $cik AND as_of <= $session
            )
            ORDER BY partners.rank LIMIT $limit
            """,
            {"cik": cik, "session": self.session, "limit": limit},
        )
        companies = self.companies([partner for partner, _, _ in rows])
        return [
            models.Partner(company=companies[partner], correlation=correlation, measured_on=day)
            for partner, correlation, day in rows
        ]

    def headlines(
        self, cik: int, limit: int, after: datetime | None = None, through: datetime | None = None
    ) -> list[models.Headline]:
        """Headlines about a company published by the moment, after `after` and through
        `through` where given, newest first."""
        end = self.moment if through is None else min(through, self.moment)
        rows = self.rows(
            """
            SELECT created_at, headline, summary, url, source FROM headlines
            WHERE cik = $cik AND created_at <= $end AND created_at > $after
            ORDER BY created_at DESC LIMIT $limit
            """,
            {
                "cik": cik,
                "end": end,
                "after": after or datetime.min.replace(tzinfo=UTC),
                "limit": limit,
            },
        )
        return [
            models.Headline(
                published_at=published, headline=headline, summary=summary, url=url, source=source
            )
            for published, headline, summary, url, source in rows
        ]

    def upcoming(self, ciks: Sequence[int], first: date) -> pl.DataFrame:
        """Each company's next release from `first` on, as the latest calendar fetched by the
        moment has it, with consensus and the latest Implied move quoted for it."""
        return self.frame(
            """
            WITH calendar AS (
                SELECT * FROM earnings_dates
                WHERE known_at = (
                        SELECT max(known_at) FROM earnings_dates WHERE known_at <= $moment
                    )
                    AND known_at > $moment - INTERVAL 4 DAY
                    AND release_date >= $first AND cik IN (SELECT unnest($ciks::BIGINT[]))
            ), quotes AS (
                SELECT cik, release_date, arg_max(implied_move, known_at) AS implied_move,
                    arg_max(expiry, known_at) AS expiry, max(known_at) AS quoted_at
                FROM option_moves WHERE known_at <= $moment GROUP BY ALL
            )
            SELECT calendar.*, quotes.implied_move, quotes.expiry, quotes.quoted_at
            FROM calendar LEFT JOIN quotes USING (cik, release_date)
            QUALIFY row_number() OVER (PARTITION BY cik ORDER BY release_date) = 1
            """,
            {"ciks": list(ciks), "first": first, "moment": self.moment},
        )

    def consensus(self, cik: int, day: date) -> models.Consensus | None:
        """What the last calendar fetched before a release expected of it."""
        rows = self.rows(
            """
            SELECT eps_estimate, revenue_estimate, feed FROM earnings_dates
            WHERE cik = $cik AND release_date BETWEEN $day::DATE - 3 AND $day::DATE + 3
                AND known_at <= $moment AND known_at::DATE <= release_date
            ORDER BY known_at DESC LIMIT 1
            """,
            {"cik": cik, "day": day, "moment": self.moment},
        )
        if not rows or rows[0][:2] == (None, None):
            return None
        eps, revenue, feed = rows[0]
        return models.Consensus(eps=eps, revenue=revenue, feed=feed)

    def industry(self, cik: int) -> str | None:
        """The description of the company's latest industry code."""
        rows = self.rows(
            """
            SELECT description FROM industries WHERE sic = (
                SELECT arg_max(sic, session) FROM prices WHERE cik = $cik AND session <= $session
            )
            """,
            {"cik": cik, "session": self.session},
        )
        return rows[0][0] if rows else None

    def published(self, dataset: str) -> bool:
        """Whether a pipeline table had any partitions when the database was published."""
        rows = self.rows(
            "SELECT partitions FROM inputs WHERE dataset = $dataset", {"dataset": dataset}
        )
        return bool(rows and rows[0][0])

    def links(self, ciks: Sequence[int]) -> tuple[pl.DataFrame, pl.DataFrame]:
        """The companies' Links whose Validity periods are open at the moment, as computed from
        what was known then, and the evidence of each one's current period."""
        evidence = self.frame(
            """
            SELECT * FROM link_evidence
            WHERE (a_cik IN (SELECT unnest($ciks::BIGINT[]))
                    OR b_cik IN (SELECT unnest($ciks::BIGINT[])))
                AND accepted_at <= $moment
            """,
            {"ciks": list(ciks), "moment": self.moment},
        )
        firms = sorted(
            set(evidence.get_column("a_cik").drop_nulls())
            | set(evidence.get_column("b_cik").drop_nulls())
        )
        known = {"ciks": firms, "moment": self.moment}
        periods = links_known_at(
            evidence,
            self.frame(
                """
                SELECT cik, accepted_at FROM link_reports
                WHERE cik IN (SELECT unnest($ciks::BIGINT[])) AND accepted_at <= $moment
                """,
                known,
            ),
            self.frame(
                """
                SELECT cik, form, accepted_at FROM delisting_filings
                WHERE cik IN (SELECT unnest($ciks::BIGINT[])) AND accepted_at <= $moment
                """,
                known,
            ),
            self.frame(
                """
                SELECT cik, known_at, sic FROM sic_history
                WHERE cik IN (SELECT unnest($ciks::BIGINT[])) AND known_at <= $moment
                """,
                known,
            ),
            self.moment,
        )
        current = evidence.join(periods.select("link_id", "valid_from"), on="link_id").filter(
            pl.col("accepted_at") >= pl.col("valid_from")
        )
        return periods, current

    def external_names(self, keys: Sequence[str]) -> dict[str, str]:
        """How the latest report known at the moment that names each External entity spells it."""
        rows = self.rows(
            """
            SELECT key, arg_max(name, accepted_at) FROM external_names
            WHERE key IN (SELECT unnest($keys::VARCHAR[])) AND accepted_at <= $moment
            GROUP BY key
            """,
            {"keys": list(keys), "moment": self.moment},
        )
        return dict(rows)

    def reports_read(self, cik: int) -> list[tuple[str, datetime]]:
        """The company's annual reports read for Links and known at the moment, latest first."""
        return [
            (accession, accepted_at)
            for accession, accepted_at in self.rows(
                """
                SELECT accession, accepted_at FROM link_reports
                WHERE cik = $cik AND accepted_at <= $moment ORDER BY accepted_at DESC
                """,
                {"cik": cik, "moment": self.moment},
            )
        ]

    def unnamed_dependencies(self, cik: int) -> pl.DataFrame:
        """The Unnamed dependencies of the company's latest annual report read for Links, unless
        15 months have passed since it without another."""
        reports = self.reports_read(cik)
        if not reports or add_months(reports[0][1], RENEWAL_MONTHS) <= self.moment:
            return pl.DataFrame()
        return self.frame(
            "SELECT * FROM unnamed_dependencies WHERE accession = $accession ORDER BY passage",
            {"accession": reports[0][0]},
        )

    def card_reads(self, accessions: Sequence[str]) -> set[str]:
        """The disclosures among `accessions` read for their Shock card."""
        rows = self.rows(
            """
            SELECT accession FROM card_reads
            WHERE accession IN (SELECT unnest($accessions::VARCHAR[]))
            """,
            {"accessions": list(accessions)},
        )
        return {row[0] for row in rows}

    def card_rows(self, table: str, accessions: Sequence[str]) -> pl.DataFrame:
        """A Shock card table's rows of the disclosures, known at the moment."""
        return self.frame(
            f"""
            SELECT * FROM {table}
            WHERE accession IN (SELECT unnest($accessions::VARCHAR[])) AND accepted_at <= $moment
            ORDER BY accepted_at, accession
            """,
            {"accessions": list(accessions), "moment": self.moment},
        )

    def known_ciks(self, ciks: Sequence[int]) -> set[int]:
        """The companies among `ciks` that have prices at all."""
        rows = self.rows(
            "SELECT DISTINCT cik FROM prices WHERE cik IN (SELECT unnest($ciks::BIGINT[]))",
            {"ciks": list(ciks)},
        )
        return {row[0] for row in rows}


def filing_url(cik: int, accession: str) -> str:
    """A filing's index page on EDGAR."""
    return f"{EDGAR_ARCHIVES}/{cik}/{accession.replace('-', '')}/{accession}-index.htm"


def _disclosure(row: Mapping[str, Any]) -> models.Disclosure:
    return models.Disclosure(
        accession=row["accession"],
        form=row["form"],
        accepted_at=row["accepted_at"],
        items=row["items"],
        url=filing_url(row["cik"], row["accession"]),
    )
