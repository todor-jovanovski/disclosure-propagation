"""Whose shares each security is, session by session (spec 3.2).

A price query matches a security to every company that ever showed one of its tickers, so some
securities have several: the old and the new registrant of a reorganization, a parent and a
subsidiary that file one report, the successive holders of a ticker, and companies that only share
a symbol. AirXpanders put the AXP it had in Sydney on its cover page, First Majestic Silver the FR
it has in Toronto, and shells traded over the counter tag whatever they like.

A company claims a security on each day it is seen with the symbol the security then traded under,
on the cover page of a report or in SEC's ticker file, and denies it with a cover page that names
other symbols only. The holders of a security are the sequence of its companies that the fewest of
these contradict, where a company can hardly hold a security before its first report, and each
change of holder has to settle a contradiction. Between the last claim of one holder and the first
of the next, the change falls on the end of the shares the new holder had before, else on the day
the security changed its symbol and the old holder fell silent, as when a blank check merges, else
on the last report of the old one, else on the first report of the new one.

SEC's ticker file also rules companies out. A company that reported while the file gave the
security to another, and that no capture ever gives it to, is no holder, unless it came before
that other. Until October 2019 the
file was a list of 2015 that kept the tickers companies had left, so its captures until then count
for that and never as claims; and claims start with July 2020, from when it was maintained.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import groupby, pairwise

import numpy as np
import polars as pl

from disprop.steps.listings import MAINTAINED_FROM, STOPPED_REPORTING

# What a change of holder costs, in contradicted claims: one claim is reason enough at the end of a
# security's life, while a lone claim amid another's takes two changes and loses.
CHANGE_COST = 0.9
# What each session held before the holder's first report costs, a month being as bad as a
# contradiction, except for a new listing, whose first report can follow its first trade.
UNREPORTED_COST = 0.05
NEW_LISTING = timedelta(days=92)
# The captures of SEC's ticker file before this day all hold its contents of about LISTED_AS_OF.
REFRESHED = date(2019, 10, 1)
LISTED_AS_OF = date(2015, 10, 1)
# A company that reports files something at least every quarter.
LONGEST_SILENCE = timedelta(days=100)
# A claim still counts this long after the security's last trade, as the file is captured monthly.
CLAIM_SLACK = timedelta(days=31)

STRETCHES_SCHEMA: dict[str, pl.DataType] = {
    "security": pl.String(),
    "cik": pl.Int64(),
    "since": pl.Date(),
}


@dataclass
class _Company:
    """What is known of one of a security's companies."""

    cik: int
    # The day of each report and its accession, in order.
    reports: list[tuple[date, str]] = field(default_factory=list)
    claims: list[date] = field(default_factory=list)
    denials: list[date] = field(default_factory=list)
    # The last sessions of the other securities it was matched to.
    ended: list[date] = field(default_factory=list)

    @property
    def first_report(self) -> date | None:
        return self.reports[0][0] if self.reports else None

    def last_report_without(self, other: "_Company") -> date | None:
        """Its last report that the other company did not file with it."""
        shared = {accession for _, accession in other.reports}
        return max(
            (day for day, accession in self.reports if accession not in shared), default=None
        )


def symbol_spans(symbols: pl.DataFrame, traded: pl.DataFrame) -> pl.DataFrame:
    """The days on which a sighting of a symbol is one of the security: those it traded under it.

    `symbols` holds each security's symbols (`security`, `symbol`, `valid_from`, `valid_to`) and
    `traded` its sessions. A security that trades when the data start did so before.
    """
    data_start = traded.get_column("session").min()
    lives = traded.group_by("security").agg(pl.col("session").max().alias("ended"))
    return (
        symbols.select("security", "symbol", "valid_from", "valid_to")
        .unique()
        .join(lives, on="security")
        .select(
            "security",
            "symbol",
            pl.when(pl.col("valid_from") > data_start).then(pl.col("valid_from")).alias("from"),
            pl.min_horizontal("valid_to", pl.col("ended") + CLAIM_SLACK).alias("to"),
        )
    )


def _of_security(sightings: pl.DataFrame, spans: pl.DataFrame) -> pl.DataFrame:
    """Each sighting (`cik`, `symbol`, `date`) with the securities that traded under its symbol."""
    return sightings.join(spans, on="symbol").filter(
        pl.col("from").is_null() | (pl.col("date") >= pl.col("from")),
        pl.col("date") <= pl.col("to"),
    )


def reporting_spans(reports: pl.DataFrame) -> pl.DataFrame:
    """From when until when each company reported (`cik`, `first`, `last`), `last` null for one
    that still does."""
    spans = reports.group_by("cik").agg(
        pl.col("date").min().alias("first"), pl.col("date").max().alias("last")
    )
    return spans.with_columns(
        pl.when(pl.col("last") < pl.col("last").max() - STOPPED_REPORTING).then(pl.col("last"))
    )


def claims(
    matched: pl.DataFrame,
    spans: pl.DataFrame,
    covers: pl.DataFrame,
    captures: pl.DataFrame,
    reporting: pl.DataFrame,
) -> pl.DataFrame:
    """The days on which companies claimed the securities matched to them: (security, cik, date).

    `matched` holds the pairs (`cik`, `security`), `spans` the securities' symbols as
    `symbol_spans` gives them, `covers` the symbols on each company's cover pages, `captures`
    those SEC's ticker file gave it (`cik`, `symbol`, `date`), and `reporting` the companies'
    `reporting_spans`, after which the file's sightings are stale.
    """
    maintained = captures.filter(pl.col("date") >= MAINTAINED_FROM.date())
    columns = ["cik", "symbol", "date"]
    return (
        _of_security(pl.concat([covers.select(columns), maintained.select(columns)]), spans)
        .join(matched, on=["cik", "security"], how="semi")
        .join(reporting, on="cik")
        .filter(pl.col("last").is_null() | (pl.col("date") <= pl.col("last")))
        .select("security", "cik", "date")
        .unique()
    )


def denials(matched: pl.DataFrame, spans: pl.DataFrame, covers: pl.DataFrame) -> pl.DataFrame:
    """The days on which a company's cover page named only other symbols than the security's."""
    held = spans.rename({"symbol": "traded_as"})
    return (
        covers.join(matched, on="cik")
        .join(held, on="security")
        .filter(
            pl.col("from").is_null() | (pl.col("date") >= pl.col("from")),
            pl.col("date") <= pl.col("to"),
        )
        .group_by("security", "cik", "date")
        .agg((pl.col("symbol") == pl.col("traded_as")).any().alias("named"))
        .filter(~pl.col("named"))
        .select("security", "cik", "date")
    )


def ruled_out(
    matched: pl.DataFrame,
    spans: pl.DataFrame,
    captures: pl.DataFrame,
    reporting: pl.DataFrame,
    claimed: pl.DataFrame,
) -> pl.DataFrame:
    """The matched pairs SEC's ticker file speaks against: (cik, security).

    A company that claimed the security before the one the file gives it to had reported at all is
    the registrant that came before, which can go on reporting as a subsidiary.
    """
    contents = captures.with_columns(
        pl.when(pl.col("date") < REFRESHED)
        .then(pl.lit(LISTED_AS_OF))
        .otherwise(pl.col("date"))
        .alias("date")
    ).unique()
    reported = (pl.col("date") >= pl.col("first")) & (
        pl.col("last").is_null() | (pl.col("date") <= pl.col("last"))
    )
    listed = (
        _of_security(contents, spans)
        .join(matched, on=["cik", "security"], how="semi")
        .select("security", "cik", "date")
    )
    holders = listed.join(reporting, on="cik").filter(reported)
    formed = holders.group_by("security").agg(pl.col("first").min().alias("formed"))
    came_before = claimed.join(formed, on="security").filter(pl.col("date") < pl.col("formed"))
    return (
        matched.join(listed, on=["cik", "security"], how="anti")
        .join(came_before, on=["cik", "security"], how="anti")
        .join(reporting, on="cik")
        .join(holders.select("security", "date").unique(), on="security")
        .filter(reported)
        .select("cik", "security")
        .unique()
    )


def _costs(days: Sequence[date], companies: Sequence[_Company], is_listing: bool) -> np.ndarray:
    """What holding the security on each day costs each company, in contradictions."""
    costs = np.zeros((len(days), len(companies)))
    grid = np.array(days, dtype="datetime64[D]")

    def position(day: date) -> int:
        return min(int(np.searchsorted(grid, np.datetime64(day))), len(days) - 1)

    for index, company in enumerate(companies):
        for day in company.claims:
            others = [k for k, other in enumerate(companies) if day not in other.claims]
            costs[position(day), others] += 1
        for day in company.denials:
            costs[position(day), index] += 1
        first = company.first_report
        if first is None:
            costs[:, index] += UNREPORTED_COST
        elif not (is_listing and first - days[0] <= NEW_LISTING):
            costs[: int(np.searchsorted(grid, np.datetime64(first))), index] += UNREPORTED_COST
    claimed = [day for company in companies for day in company.claims]
    silent = [index for index, company in enumerate(companies) if not company.claims]
    if claimed:
        costs[position(min(claimed)) :, silent] = np.inf
        return costs
    # Where nobody claims the security, only the reports tell the successor from the company gone.
    for index, company in enumerate(companies):
        if company.reports:
            costs[int(np.searchsorted(grid, np.datetime64(company.reports[-1][0]))) :, index] += (
                UNREPORTED_COST
            )
    return costs


def _cheapest(costs: np.ndarray) -> list[int]:
    """The company on each day along the sequence of least cost (Viterbi's algorithm)."""
    count = costs.shape[1]
    total = costs[0].copy()
    came_from = np.zeros(costs.shape, dtype=int)
    for day in range(1, len(costs)):
        best = int(total.argmin())
        changed = total[best] + CHANGE_COST
        came_from[day] = np.where(total <= changed, np.arange(count), best)
        total = np.minimum(total, changed) + costs[day]
    path = [int(total.argmin())]
    for day in range(len(costs) - 1, 0, -1):
        path.append(int(came_from[day][path[-1]]))
    return path[::-1]


def _takeover(
    before: _Company, after: _Company, since: date, start: date, renamed: Sequence[date]
) -> date:
    """When `after` took over from `before`, which held the security from `since`: some day between
    the last claim before `start`, the first day the least contradicted sequence gives `after`,
    and the first claim from then on. `renamed` holds the days the security changed its symbol."""
    last_claim = max((day for day in before.claims if since <= day < start), default=since)
    first_claim = min((day for day in after.claims if day >= start), default=start)
    ended = max((day for day in after.ended if last_claim <= day < first_claim), default=None)
    if ended is not None:
        return ended + timedelta(days=1)
    last_report = before.last_report_without(after)
    new_symbol = max((day for day in renamed if last_claim < day <= first_claim), default=None)
    if new_symbol is not None and (
        last_report is None or abs(last_report - new_symbol) <= LONGEST_SILENCE
    ):
        return new_symbol
    if last_report is not None and last_claim <= last_report < first_claim:
        return last_report + timedelta(days=1)
    first_report = after.first_report
    if first_report is not None and last_claim < first_report <= first_claim:
        return first_report
    return first_claim


def holders(
    days: Sequence[date],
    companies: Sequence[_Company],
    *,
    is_listing: bool,
    renamed: Sequence[date] = (),
) -> list[tuple[int, date]]:
    """The companies that held a security over its `days`, each with the day it took over;
    `is_listing` says that the security began to trade on the first, and `renamed` holds the days
    it changed its symbol."""
    # Between companies that nothing tells apart, the one that registered last.
    ranked = sorted(companies, key=lambda c: (c.first_report or date.min, -c.cik), reverse=True)
    path = _cheapest(_costs(days, ranked, is_listing))
    held = [
        (ranked[index], days[next(run)])
        for index, run in groupby(range(len(path)), path.__getitem__)
    ]
    found = [(held[0][0].cik, days[0])]
    for (before, _), (after, start) in pairwise(held):
        found.append((after.cik, _takeover(before, after, found[-1][1], start, renamed)))
    return found


def _by_company(frame: pl.DataFrame) -> Mapping[tuple[str, int], list[date]]:
    """The sorted days of each (`security`, `cik`)."""
    days = frame.sort("date").group_by("security", "cik", maintain_order=True).agg("date")
    return {(security, cik): found for security, cik, found in days.iter_rows()}


def stretches(
    matched: pl.DataFrame,
    symbols: pl.DataFrame,
    traded: pl.DataFrame,
    calendar: pl.DataFrame,
    covers: pl.DataFrame,
    captures: pl.DataFrame,
    reports: pl.DataFrame,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Each security's holders, with the first day each held it (security, cik, since), and the
    evidence that a company held one: its claims and its first report (security, cik, date).

    `matched` holds the companies each security was matched to (`cik`, `security`); `symbols` its
    symbols over time; `traded` its sessions; `calendar` every session (`session`); `covers` and
    `captures` the symbols each company was seen with (`cik`, `symbol`, `date`); and `reports`
    each company's annual, quarterly and current reports (`cik`, `accession`, `date`).
    """
    matched = matched.select("cik", "security").unique()
    shared = pl.len().over("security") > 1
    disputed = matched.filter(shared)
    spans = symbol_spans(symbols, traded)
    every_claim = claims(matched, spans, covers, captures, reporting_spans(reports))
    spans = spans.join(disputed, on="security", how="semi")
    reporting = reporting_spans(reports)
    disputed = disputed.join(
        ruled_out(disputed, spans, captures, reporting, every_claim),
        on=["cik", "security"],
        how="anti",
    )
    claimed = _by_company(every_claim.join(disputed, on=["cik", "security"], how="semi"))
    denied = _by_company(denials(disputed, spans, covers))
    filed: dict[int, list[tuple[date, str]]] = {}
    for cik, day, accession in (
        reports.join(disputed, on="cik", how="semi")
        .sort("date", "accession")
        .select("cik", "date", "accession")
        .iter_rows()
    ):
        filed.setdefault(cik, []).append((day, accession))
    data_start = traded.get_column("session").min()
    earlier = calendar.filter(
        pl.col("session").is_between(
            pl.lit(LISTED_AS_OF).dt.truncate("1y"), data_start, closed="left"
        )
    )
    before_start = earlier.get_column("session").sort().to_list()
    sessions = {
        str(security): days
        for security, days in traded.join(disputed, on="security", how="semi")
        .group_by("security")
        .agg(pl.col("session").unique().sort())
        .iter_rows()
    }
    lives = matched.join(
        traded.group_by("security").agg(pl.col("session").max().alias("ended")), on="security"
    )
    ended = {
        cik: dict(zip(securities, days, strict=True))
        for cik, securities, days in lives.group_by("cik").agg("security", "ended").iter_rows()
    }
    renamed = {
        str(security): days[1:]
        for security, days in symbols.group_by("security")
        .agg(pl.col("valid_from").unique().sort())
        .iter_rows()
    }
    rows: list[tuple[str, int, date]] = []
    for (security,), group in disputed.sort("security", "cik").group_by(
        "security", maintain_order=True
    ):
        security = str(security)
        companies = [
            _Company(
                cik,
                filed.get(cik, []),
                claimed.get((security, cik), []),
                denied.get((security, cik), []),
                [day for other, day in ended[cik].items() if other != security],
            )
            for cik in group.get_column("cik")
        ]
        days = sessions[security]
        is_listing = days[0] != data_start
        grid = days if is_listing else before_start + days
        held_by = holders(grid, companies, is_listing=is_listing, renamed=renamed[security])
        rows += [(security, cik, since) for cik, since in held_by]
    alone = matched.filter(~shared).select("security", "cik", pl.lit(date.min).alias("since"))
    found = pl.DataFrame(rows, schema=STRETCHES_SCHEMA, orient="row")
    held = pl.concat([alone.cast(pl.Schema(STRETCHES_SCHEMA)), found]).sort("security", "since")
    first_reports = matched.join(reporting, on="cik").select(
        "security", "cik", pl.col("first").alias("date")
    )
    return held, pl.concat([every_claim, first_reports]).unique()
