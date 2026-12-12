"""The API's responses, assembled from the serving database as known at one moment.

Until the Predictive track is frozen, every range is a Baseline range and no response pairs an Event
with the returns after it (spec 16.3).
"""

import math
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import polars as pl

from disprop.api import models
from disprop.api.calendar import estimate_release
from disprop.api.history import adjusted_closes, holdings_values
from disprop.api.serving import View
from disprop.baseline_ranges import COVERAGES, HORIZONS
from disprop.portfolio import portfolio_ranges, portfolio_series

EASTERN = ZoneInfo("America/New_York")
# Returns read for a portfolio's range: the 12 calibration months and the volatility's warm-up.
PORTFOLIO_HISTORY = timedelta(days=731)
CALENDAR_SESSIONS = 5
# Return-correlation partners shown per company, and per holding on the calendar.
PARTNERS = 5
CALENDAR_PARTNERS = 3
RECENT_EVENTS = 10


NOTES = (
    "Ranges are Baseline ranges from price history alone; Impact ranges follow once the "
    "Predictive track is frozen.",
    "Earnings dates are estimated from each company's reporting history.",
    "Officer changes appear once classified as a change of chief executive or chief financial "
    "officer.",
    '"Moves with" lists the companies whose returns moved most with a company\'s; it is not a '
    "company link.",
)


def status(view: View, api_version: str) -> models.Status:
    """What the published serving database holds; the same at every moment."""
    published_at, commit, dirty = view.rows(
        "SELECT published_at, code_commit, code_dirty FROM run", {}
    )[0]
    prices_through, filings_through = view.rows(
        """
        SELECT (SELECT max(session) FROM prices), (SELECT max(accepted_at) FROM event_disclosures)
        """,
        {},
    )[0]
    return models.Status(
        api_version=api_version,
        serving=models.Serving(published_at=published_at, code_commit=commit, code_dirty=dirty),
        prices_through=prices_through,
        filings_through=filings_through,
        notes=list(NOTES),
    )


def company_ranges(row: Mapping[str, Any] | None) -> tuple[list[models.Range], str | None]:
    """A company's Baseline ranges from its latest closed session's volatility and multipliers."""
    if row is None:
        return [], "no price at the latest session"
    multipliers = {
        (horizon, coverage): row[f"q{round(coverage * 100)}_{horizon}d"]
        for horizon in HORIZONS
        for coverage in COVERAGES
    }
    sigma = row["sigma"]
    if sigma is None or None in multipliers.values():
        return [], "not enough price history for a Baseline range"
    return [
        _range(horizon, coverage, multiplier * sigma * math.sqrt(horizon))
        for (horizon, coverage), multiplier in multipliers.items()
    ], None


def _range(horizon: int, coverage: float, half_width: float) -> models.Range:
    return models.Range(
        kind="baseline",
        horizon_days=horizon,
        coverage=coverage,
        lower=-half_width,
        upper=half_width,
    )


def next_releases(view: View, ciks: Sequence[int]) -> dict[int, models.UpcomingEvent]:
    """The next Earnings Event of each company that traded at the latest session, estimated from
    its releases known at the moment."""
    trading = view.prices(ciks).get_column("cik").to_list()
    earnings = view.disclosures(trading).filter(pl.col("event_class") == "earnings")
    today = view.moment.astimezone(EASTERN).date()
    estimates = {}
    for (cik,), releases in earnings.group_by("cik"):
        estimate = estimate_release(releases.get_column("event_date").to_list(), today)
        session = None if estimate is None else view.session_on_or_after(estimate)
        if session is not None:
            estimates[int(cik)] = session
    companies = view.companies(sorted(estimates))
    return {
        cik: models.UpcomingEvent(company=companies[cik], release_date=day, estimated=True)
        for cik, day in estimates.items()
    }


def portfolio_ranges_at(
    view: View, values: Mapping[int, float], horizons: Sequence[int] = HORIZONS
) -> tuple[list[models.Range], str | None]:
    """The Baseline ranges of a portfolio holding `values` at the latest closed session."""
    total = sum(values.values())
    if view.session is None or total <= 0:
        return [], None
    weights = {cik: value / total for cik, value in values.items()}
    ciks = sorted(weights)
    series = portfolio_series(
        view.price_history(ciks, view.session - PORTFOLIO_HISTORY),
        view.event_windows(ciks),
        weights,
    )
    result = portfolio_ranges(series, view.session)
    ranges = [
        _range(item.horizon, item.coverage, item.half_width)
        for item in result.ranges
        if item.horizon in horizons
    ]
    return ranges, result.withheld


def portfolio(view: View, holdings: models.Holdings) -> models.Portfolio:
    shares = {position.cik: position.shares for position in holdings.holdings}
    ciks = [*shares, *holdings.watchlist]
    companies = view.companies(ciks)
    prices = {row["cik"]: row for row in view.prices(ciks).iter_rows(named=True)}
    releases = next_releases(view, ciks)
    values = {cik: count * prices[cik]["close"] for cik, count in shares.items() if cik in prices}
    total = sum(values.values())
    entries = []
    for cik in ciks:
        row = prices.get(cik)
        ranges, note = company_ranges(row)
        value = values.get(cik)
        entries.append(
            models.PortfolioEntry(
                company=companies[cik],
                relation="holding" if cik in shares else "watchlist",
                shares=shares.get(cik),
                price=None
                if row is None
                else models.Price(session=row["session"], close=row["close"]),
                value=value,
                weight=None if value is None or total <= 0 else value / total,
                ranges=ranges,
                range_note=note,
                next_event=releases.get(cik),
            )
        )
    ranges, note = portfolio_ranges_at(view, values)
    left_out = _left_out(view, [companies[cik] for cik in shares if cik not in values], "range")
    if left_out is not None:
        note = left_out if note is None else f"{note}; {left_out}"
    return models.Portfolio(
        as_of=view.moment,
        session=view.session,
        value=total if values else None,
        entries=entries,
        ranges=ranges,
        range_note=note,
    )


def _left_out(view: View, unpriced: Sequence[models.Company], what: str) -> str | None:
    """Why holdings without a price at the latest session are missing from `what`."""
    if not unpriced or view.session is None:
        return None
    names = ", ".join(company.symbol or str(company.cik) for company in unpriced)
    return f"{names} had no price on {view.session}, so the {what} leaves it out"


def _closes(view: View, ciks: Sequence[int], sessions: int) -> pl.DataFrame:
    """The companies' adjusted closes over the latest `sessions` closed sessions."""
    first = view.latest_sessions_from(sessions)
    if first is None or not ciks:
        return pl.DataFrame(schema={"cik": pl.Int64, "session": pl.Date, "close": pl.Float64})
    return adjusted_closes(view.price_history(ciks, first))


def price_history(view: View, cik: int, sessions: int) -> models.PriceHistory | None:
    """A company's adjusted closes, or None when it has not traded by the moment."""
    company = view.companies([cik])[cik]
    if company.symbol is None:
        return None
    return models.PriceHistory(
        as_of=view.moment,
        company=company,
        closes=[
            models.Price(session=session, close=close)
            for _, session, close in _closes(view, [cik], sessions).iter_rows()
        ],
    )


def portfolio_history(
    view: View, holdings: models.Holdings, sessions: int
) -> models.PortfolioHistory:
    """What the holdings priced at the latest session were worth at each of the latest closes."""
    shares = {position.cik: position.shares for position in holdings.holdings}
    priced = set(view.prices(list(shares)).get_column("cik").to_list())
    included = {cik: count for cik, count in shares.items() if cik in priced}
    values = holdings_values(_closes(view, list(included), sessions), included)
    unpriced = [cik for cik in shares if cik not in priced]
    companies = view.companies(unpriced)
    return models.PortfolioHistory(
        as_of=view.moment,
        values=[
            models.PortfolioValue(session=session, value=value)
            for session, value in values.iter_rows()
        ],
        note=_left_out(view, [companies[cik] for cik in unpriced], "history"),
    )


def calendar(view: View, holdings: models.Holdings) -> models.Calendar:
    """The Earnings Events expected over the coming five sessions at the held and watched
    companies and at the companies whose returns move with theirs."""
    sessions = view.sessions_after(CALENDAR_SESSIONS)
    held = [position.cik for position in holdings.holdings]
    relations: dict[int, tuple[models.Relation, models.Company | None]] = {}
    relations |= dict.fromkeys(held, ("holding", None))
    relations |= dict.fromkeys(holdings.watchlist, ("watchlist", None))
    for cik in list(relations):
        for partner in view.partners(cik, CALENDAR_PARTNERS):
            if partner.company.cik not in relations:
                via = view.companies([cik])[cik]
                relations[partner.company.cik] = ("moves_with", via)
    releases = next_releases(view, list(relations)) if sessions else {}
    entries = [
        models.CalendarEntry(event=release, relation=relations[cik][0], via=relations[cik][1])
        for cik, release in releases.items()
        if sessions[0] <= release.release_date <= sessions[-1]
    ]
    order = {"holding": 0, "watchlist": 1, "moves_with": 2}
    entries.sort(key=lambda entry: (entry.event.release_date, order[entry.relation]))
    prices = {row["cik"]: row for row in view.prices(held).iter_rows(named=True)}
    values = {
        position.cik: position.shares * prices[position.cik]["close"]
        for position in holdings.holdings
        if position.cik in prices
    }
    ranges, note = portfolio_ranges_at(view, values, horizons=(CALENDAR_SESSIONS,))
    return models.Calendar(
        as_of=view.moment, sessions=sessions, entries=entries, ranges=ranges, range_note=note
    )


def company_detail(view: View, cik: int) -> models.CompanyDetail | None:
    """A company's detail, or None when it has not traded by the moment."""
    company = view.companies([cik])[cik]
    if company.symbol is None:
        return None
    rows = view.prices([cik]).to_dicts()
    row = rows[0] if rows else None
    ranges, note = company_ranges(row)
    return models.CompanyDetail(
        as_of=view.moment,
        company=company,
        industry=view.industry(cik),
        price=None if row is None else models.Price(session=row["session"], close=row["close"]),
        ranges=ranges,
        range_note=note,
        next_event=next_releases(view, [cik]).get(cik),
        recent_events=view.events([cik])[:RECENT_EVENTS],
        moves_with=view.partners(cik, PARTNERS),
    )


def event_detail(view: View, event_id: str) -> models.EventDetail | None:
    """The Event that a disclosure known at the moment belongs to, as known then."""
    cik = view.source_of(event_id)
    if cik is None:
        return None
    event = next(
        event
        for event in view.events([cik])
        if any(disclosure.accession == event_id for disclosure in event.disclosures)
    )
    return models.EventDetail(
        as_of=view.moment, event=event, moves_with=view.partners(cik, PARTNERS)
    )


def updates(view: View, holdings: models.Holdings, since: datetime, limit: int) -> models.Updates:
    """Releases at held and watched companies accepted after `since`, latest first."""
    relations: dict[int, models.Membership] = {
        position.cik: "holding" for position in holdings.holdings
    }
    relations |= dict.fromkeys(holdings.watchlist, "watchlist")
    new = view.disclosures(list(relations), since=since).sort("accepted_at", descending=True)
    new = new.head(limit)
    events = {
        disclosure.accession: event
        for event in view.events(sorted(set(new.get_column("cik").to_list())))
        for disclosure in event.disclosures
    }
    return models.Updates(
        as_of=view.moment,
        updates=[
            models.Update(
                update_id=row["accession"],
                kind="release",
                at=row["accepted_at"],
                relation=relations[row["cik"]],
                event=events[row["accession"]],
            )
            for row in new.iter_rows(named=True)
        ],
    )
