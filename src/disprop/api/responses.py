"""The API's responses, assembled from the serving database as known at one moment.

Until the Predictive track is frozen, every range is a Baseline range and no response pairs an Event
with the returns after it (spec 16.3): the serving database then holds no forecast, and the parts
that read them (`disprop.api.forecasts`) are empty.
"""

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import polars as pl

from disprop.api import forecasts as predicted
from disprop.api import models
from disprop.api.alerts import alerts
from disprop.api.calendar import estimate_release
from disprop.api.history import adjusted_closes, holdings_values
from disprop.api.serving import View, filing_url
from disprop.api.urgency import baseline_urgency, hours_to_session, impact_urgency, link_weight
from disprop.baseline_ranges import COVERAGES, HORIZONS
from disprop.masking import fill_names
from disprop.network import LEVELS, link_attributes
from disprop.portfolio import portfolio_ranges, portfolio_series
from disprop.steps.novelty import KIND_STRENGTH

EASTERN = ZoneInfo("America/New_York")
# Returns read for a portfolio's range: the 12 calibration months and the volatility's warm-up.
PORTFOLIO_HISTORY = timedelta(days=731)
CALENDAR_SESSIONS = 5
# Return-correlation partners shown per company, and per holding on the calendar.
PARTNERS = 5
CALENDAR_PARTNERS = 3
RECENT_EVENTS = 10
HEADLINES = 10


BASELINE_NOTE = (
    "Ranges are Baseline ranges from price history alone; Impact ranges follow once the "
    "Predictive track is frozen."
)
IMPACT_NOTE = (
    "Impact ranges and expected impacts are research forecasts of returns beyond the market's; "
    "Baseline ranges come from price history alone."
)
NOTES = (
    "Earnings dates come from a calendar feed where one lists the company, else they are "
    "estimated from its reporting history and say so.",
    "Consensus estimates and implied moves are context from other sources; no forecast reads them.",
    "Officer changes appear once classified as a change of chief executive or chief financial "
    "officer.",
    '"Moves with" lists the companies whose returns moved most with a company\'s; it is not a '
    "company link.",
    "Links are rebuilt as of each moment from the annual reports known then, and a delisting "
    "ends a company's Links once its deregistration is filed.",
    "Shock statements were typed with the company's names masked; their quotes are shown as filed.",
)
ROLES = ("customer", "supplier", "competitor")


def status(view: View, api_version: str, live: models.LiveStatus | None) -> models.Status:
    """What the published serving database holds, the same at every moment, and how the live
    pipeline is doing."""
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
        live=live,
        alerts=alerts(view, live, view.moment),
        notes=[IMPACT_NOTE if predicted.has_forecasts(view) else BASELINE_NOTE, *NOTES],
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
    """The next Earnings Event of each company that traded at the latest session, from the calendar
    feed where it lists the company, else estimated from its releases known at the moment."""
    trading = view.prices(ciks).get_column("cik").to_list()
    today = view.moment.astimezone(EASTERN).date()
    listed = {row["cik"]: row for row in view.upcoming(trading, today).iter_rows(named=True)}
    unlisted = [cik for cik in trading if cik not in listed]
    earnings = view.disclosures(unlisted).filter(pl.col("event_class") == "earnings")
    estimates = {}
    for (cik,), releases in earnings.group_by("cik"):
        estimate = estimate_release(releases.get_column("event_date").to_list(), today)
        session = None if estimate is None else view.session_on_or_after(estimate)
        if session is not None:
            estimates[int(cik)] = session
    companies = view.companies(sorted({*estimates, *listed}))
    return {
        **{
            cik: models.UpcomingEvent(company=companies[cik], release_date=day, estimated=True)
            for cik, day in estimates.items()
        },
        **{cik: _listed(companies[cik], row) for cik, row in listed.items()},
    }


def _listed(company: models.Company, row: Mapping[str, Any]) -> models.UpcomingEvent:
    """A release from the calendar feed, with what the Context feeds say about it."""
    known = row["eps_estimate"] is not None or row["revenue_estimate"] is not None
    return models.UpcomingEvent(
        company=company,
        release_date=row["release_date"],
        estimated=False,
        time_of_day=row["time_of_day"],
        consensus=models.Consensus(
            eps=row["eps_estimate"], revenue=row["revenue_estimate"], feed=row["feed"]
        )
        if known
        else None,
        implied_move=None
        if row["implied_move"] is None
        else models.ImpliedMove(
            move=row["implied_move"], expiry=row["expiry"], quoted_at=row["quoted_at"]
        ),
    )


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
    companies, at the Listed firms linked to them (the Network event calendar), and at the
    companies whose returns move with theirs."""
    sessions = view.sessions_after(CALENDAR_SESSIONS)
    held = [position.cik for position in holdings.holdings]
    own = [*held, *holdings.watchlist]
    companies = view.companies(own)
    # Each company's relation, the company of the user's it relates through, and its role.
    relations: dict[int, tuple[models.Relation, models.Company | None, models.LinkRole | None]]
    relations = {cik: ("holding" if cik in held else "watchlist", None, None) for cik in own}
    links = links_of(view, own)
    for cik in own:
        for link in links[cik]:
            if link.company is not None and link.company.cik not in relations:
                relations[link.company.cik] = ("linked", companies[cik], link.role)
    for cik in own:
        for partner in view.partners(cik, CALENDAR_PARTNERS):
            if partner.company.cik not in relations:
                relations[partner.company.cik] = ("moves_with", companies[cik], None)
    prices = {row["cik"]: row for row in view.prices(held).iter_rows(named=True)}
    values = {
        position.cik: position.shares * prices[position.cik]["close"]
        for position in holdings.holdings
        if position.cik in prices
    }
    total = sum(values.values())
    weights = {cik: value / total for cik, value in values.items()} if total > 0 else {}
    week = predicted.week_forecasts(view, sessions[-1]) if sessions else pl.DataFrame()
    own_reactions = {
        cik: found[-1]
        for (_, cik, role), found in (predicted.shaped(view, week) if week.height else {}).items()
        if role == "source"
    }
    impacts = predicted.portfolio_impacts(week, weights) if week.height and weights else {}
    releases = next_releases(view, list(relations)) if sessions else {}
    entries = [
        models.CalendarEntry(
            event=release,
            relation=relations[cik][0],
            via=relations[cik][1],
            role=relations[cik][2],
            forecast=own_reactions.get(cik),
            portfolio_impact=impacts.get(cik),
        )
        for cik, release in releases.items()
        if sessions[0] <= release.release_date <= sessions[-1]
    ]
    order = {"holding": 0, "watchlist": 1, "linked": 2, "moves_with": 3}
    entries.sort(key=lambda entry: (entry.event.release_date, order[entry.relation]))
    ranges, note = portfolio_ranges_at(view, values, horizons=(CALENDAR_SESSIONS,))
    if week.height and weights:
        ranges = predicted.week_ranges(view, weights, ranges, week)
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
        network=company_network(view, cik),
        track_record=[] if row is None else predicted.baseline_record(view, row["size_group"]),
        moves_with=view.partners(cik, PARTNERS),
        headlines=view.headlines(cik, HEADLINES),
    )


def _role(link_type: str, side: str) -> models.LinkRole:
    """The role of a Link's other firm toward the firm on `side`: a Supply link runs from its
    Supplier (a) to its Customer (b)."""
    if link_type == "competition":
        return "competitor"
    return "customer" if side == "a" else "supplier"


def _order(link: models.Link) -> tuple[Any, ...]:
    """Customers, suppliers, then competitors, each the most depended on first."""
    if link.role == "customer":
        strength = (
            link.revenue_share or 0.0,
            LEVELS["supplier_dependency"].index(link.supplier_dependency),
        )
    elif link.role == "supplier":
        strength = (
            LEVELS["customer_dependency"].index(link.customer_dependency),
            LEVELS["specificity"].index(link.specificity),
        )
    else:
        strength = (LEVELS["prominence"].index(link.prominence), 0)
    return (
        ROLES.index(link.role),
        [-value for value in strength],
        link.company is None,
        link.name.casefold(),
    )


def links_of(view: View, ciks: Sequence[int]) -> dict[int, list[models.Link]]:
    """Each company's Links open at the moment, seen from it."""
    result: dict[int, list[models.Link]] = {cik: [] for cik in ciks}
    periods, evidence = view.links(ciks)
    if periods.is_empty():
        return result
    attributes = {row["link_id"]: row for row in link_attributes(evidence).iter_rows(named=True)}
    firms = {
        cik
        for column in ("a_cik", "b_cik")
        for cik in periods.get_column(column).drop_nulls().to_list()
    }
    companies = view.companies(sorted(firms | set(evidence.get_column("discloser").to_list())))
    keys = {
        key
        for column in ("a_external", "b_external")
        for key in periods.get_column(column).drop_nulls().to_list()
    }
    names = view.external_names(sorted(keys))
    reports: dict[str, list[models.LinkEvidence]] = defaultdict(list)
    for row in evidence.sort("accepted_at", descending=True).iter_rows(named=True):
        reports[row["link_id"]].append(
            models.LinkEvidence(
                discloser=companies[row["discloser"]],
                accession=row["accession"],
                accepted_at=row["accepted_at"],
                url=filing_url(row["discloser"], row["accession"]),
                quotes=row["quotes"],
            )
        )
    for period in periods.iter_rows(named=True):
        stated = attributes[period["link_id"]]
        for side, other in (("a", "b"), ("b", "a")):
            if period[f"{side}_cik"] not in result:
                continue
            other_cik: int | None = period[f"{other}_cik"]
            key: str = period[f"{other}_external"] or ""
            company = None if other_cik is None else companies[other_cik]
            name = names.get(key, key) if company is None else company.name
            role = _role(period["link_type"], side)
            link = models.Link(
                role=role,
                company=company,
                name=name or str(other_cik),
                since=period["valid_from"],
                flow=stated["flow"],
                revenue_share=stated["revenue_share"],
                supplier_dependency=stated["supplier_dependency"],
                customer_dependency=stated["customer_dependency"],
                specificity=stated["specificity"],
                prominence=stated["prominence"],
                weight=link_weight(role, stated),
                evidence=reports[period["link_id"]],
            )
            result[period[f"{side}_cik"]].append(link)
    for links in result.values():
        links.sort(key=_order)
    return result


def company_network(view: View, cik: int) -> models.CompanyNetwork | None:
    """A company's Links, Unnamed dependencies and its linked firms' recent Events; None until
    the company network is published."""
    if not view.published("resolved_link_records"):
        return None
    links = links_of(view, [cik])[cik]
    linked = sorted({link.company.cik for link in links if link.company is not None})
    return models.CompanyNetwork(
        reports_read=bool(view.reports_read(cik)),
        links=links,
        unnamed_dependencies=[
            models.UnnamedDependency(
                role=row["role"],
                label=row["label"],
                share=row["share"],
                share_of=row["share_of"],
                quote=row["quote"],
                accession=row["accession"],
                accepted_at=row["accepted_at"],
                url=filing_url(cik, row["accession"]),
            )
            for row in view.unnamed_dependencies(cik).iter_rows(named=True)
        ],
        linked_events=view.events(linked)[:RECENT_EVENTS],
    )


def targets(
    view: View, cik: int, made: Mapping[tuple[int, str], list[models.Forecast]]
) -> list[models.Target] | None:
    """The firms linked to a Source that traded at the latest session, with their ranges and what
    was forecast for them (`made`, by firm and role); None until the company network is
    published."""
    if not view.published("resolved_link_records"):
        return None
    links = links_of(view, [cik])[cik]
    linked = [link.company.cik for link in links if link.company is not None]
    prices = {row["cik"]: row for row in view.prices(linked).iter_rows(named=True)}
    result = []
    for link in links:
        if link.company is None or link.company.cik not in prices:
            continue
        ranges, note = company_ranges(prices[link.company.cik])
        result.append(
            models.Target(
                link=link,
                ranges=ranges,
                range_note=note,
                forecasts=made.get((link.company.cik, link.role), []),
            )
        )
    return result


def shock_card(view: View, event: models.Event) -> models.ShockCard | None:
    """The Event's Shock card from its disclosures known and read at the moment; None until one
    of them is read."""
    accessions = [disclosure.accession for disclosure in event.disclosures]
    if not view.card_reads(accessions):
        return None
    statements = view.card_rows("statements", accessions).sort("accepted_at", "statement")
    resolved = {
        party["cik"]
        for parties in statements.get_column("counterparties").to_list()
        for party in parties
        if party["cik"] is not None
    }
    companies = view.companies(sorted(resolved))
    kinds = view.card_rows("release_kinds", accessions).get_column("release_kind").to_list()
    return models.ShockCard(
        release_kind=min(kinds, key=KIND_STRENGTH.__getitem__) if kinds else None,
        statements=[
            _statement(row, companies, view.moment) for row in statements.iter_rows(named=True)
        ],
        figures=[
            models.ReportedFigure(
                **{field: row[field] for field in models.ReportedFigure.model_fields}
            )
            for row in view.card_rows("reported_figures", accessions).iter_rows(named=True)
        ],
        guidance=[
            models.Guidance(**{field: row[field] for field in models.Guidance.model_fields})
            for row in view.card_rows("guidance", accessions).iter_rows(named=True)
        ],
    )


def _statement(
    row: Mapping[str, Any], companies: Mapping[int, models.Company], moment: datetime
) -> models.ShockStatement:
    names = {name["placeholder"]: name["name"] for name in row["names"] or []}
    return models.ShockStatement(
        accession=row["accession"],
        channel=row["channel"],
        subject=fill_names(row["subject"], names),
        quantity_direction=row["quantity_direction"],
        tone=row["tone"],
        scope=row["scope"],
        timing=row["timing"],
        magnitude=row["magnitude"],
        stated_change=row["stated_change"] or None,
        control_subtype=row["control_subtype"],
        novelty=row["novelty"] if row["novelty_known_at"] <= moment else None,
        quote=row["quote"] or row["masked_quote"],
        masked=row["quote"] is None,
        counterparties=[
            models.StatementCounterparty(
                name=party["name"],
                role=party["role"],
                company=None if party["cik"] is None else companies[party["cik"]],
            )
            for party in row["counterparties"]
        ],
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
    closes = dict(view.sessions.select("session", "close_at").iter_rows())
    before = [session for session in closes if session < event.day0]
    # The Event carries its first disclosure's accession, whichever one was asked for.
    made = predicted.shaped(view, predicted.event_forecasts(view, [event.event_id]))
    by_firm = {(firm, role): found for (_, firm, role), found in made.items()}
    return models.EventDetail(
        as_of=view.moment,
        event=event,
        shock_card=shock_card(view, event),
        consensus=view.consensus(cik, event.event_date)
        if event.event_class == "earnings"
        else None,
        forecasts=by_firm.get((cik, "source"), []),
        targets=targets(view, cik, by_firm),
        moves_with=view.partners(cik, PARTNERS),
        headlines=view.headlines(
            cik,
            HEADLINES,
            after=closes[max(before)] if before else None,
            through=closes.get(event.window_end),
        ),
    )


def updates(view: View, holdings: models.Holdings, since: datetime, limit: int) -> models.Updates:
    """Disclosures accepted after `since` that are Events on their own, at held and watched
    companies and at the companies linked to the holdings, latest first, each with its
    Urgency."""
    exposures = _exposures(view, holdings)
    new = view.disclosures(list(exposures), since=since).sort("accepted_at", descending=True)
    new = new.head(limit)
    events = {
        disclosure.accession: event
        for event in view.events(sorted(set(new.get_column("cik").to_list())))
        for disclosure in event.disclosures
    }
    hours = hours_to_session(view.sessions, view.moment)
    effects = _update_effects(view, holdings, [event.event_id for event in events.values()])
    result = []
    for row in new.iter_rows(named=True):
        exposure = exposures[row["cik"]]
        share = effects.get(events[row["accession"]].event_id)
        result.append(
            models.Update(
                update_id=row["accession"],
                kind="release",
                at=row["accepted_at"],
                relation=exposure.relation,
                via=exposure.via,
                role=exposure.role,
                urgency=baseline_urgency(exposure.share, hours)
                if share is None
                else impact_urgency(share, exposure.share, hours),
                event=events[row["accession"]],
            )
        )
    return models.Updates(as_of=view.moment, updates=result)


def _values(view: View, holdings: models.Holdings) -> dict[int, float]:
    """What each holding priced at the latest session is worth."""
    shares = {position.cik: position.shares for position in holdings.holdings}
    closes = dict(view.prices(list(shares)).select("cik", "close").iter_rows())
    return {cik: count * closes[cik] for cik, count in shares.items() if cik in closes}


def _update_effects(
    view: View, holdings: models.Holdings, event_ids: Sequence[str]
) -> dict[str, float]:
    """How much each forecast Event changes the portfolio's outlook, in half-widths of its 1-day
    range (`forecasts.impact_share`)."""
    values = _values(view, holdings)
    total = sum(values.values())
    if not event_ids or total <= 0:
        return {}
    made = predicted.event_forecasts(view, sorted(set(event_ids)))
    day = _day_half_width(portfolio_ranges_at(view, values, horizons=(1,))[0])
    if made.is_empty() or day is None:
        return {}
    weights = {cik: value / total for cik, value in values.items()}
    release = made.filter(pl.col("moment") == "release")
    # An Event of a holding moves it by its own reaction, any other by its Transfer.
    reached = predicted.effects_on(release, weights)
    result = {}
    for (event_id,), firms in reached.group_by("event_id"):
        effect = float((firms["expected"] * firms["weight"]).sum())
        half = float((firms["half"] * firms["weight"]).sum())
        result[str(event_id)] = predicted.impact_share(effect, half, day)
    return result


EXPOSURE_SOURCES = 30


def exposure(view: View, holdings: models.Holdings) -> models.Exposure:
    """Hidden exposure: the companies the user does not hold that reach the holdings through a
    Link, by how much of the portfolio's range they can move, and what their open Events are
    forecast to do to it."""
    shares = [position.cik for position in holdings.holdings]
    values = _values(view, holdings)
    total = sum(values.values())
    weights = {cik: value / total for cik, value in values.items()} if total > 0 else {}
    effects = predicted.open_effects(view, weights) if weights else pl.DataFrame()
    impact = predicted.has_forecasts(view)
    links = links_of(view, shares)
    companies = view.companies(shares)
    paths: dict[int, list[models.ExposurePath]] = defaultdict(list)
    for held, held_links in links.items():
        for link in held_links:
            if link.company is not None and link.company.cik not in shares:
                paths[link.company.cik].append(
                    models.ExposurePath(holding=companies[held], role=link.role, weight=link.weight)
                )
    reach = _exposures(view, holdings.model_copy(update={"watchlist": []}))
    expected = (
        dict(
            effects.group_by("source_cik")
            .agg((pl.col("expected") * pl.col("weight")).sum().alias("effect"))
            .iter_rows()
        )
        if effects.height
        else {}
    )
    chosen = sorted(paths, key=lambda cik: (-abs(expected.get(cik, 0.0)), -reach[cik].share, cik))[
        :EXPOSURE_SOURCES
    ]
    named = view.companies(chosen)
    releases = next_releases(view, chosen)
    by_event = (
        [
            float(value)
            for value in effects.group_by("event_id")
            .agg((pl.col("expected") * pl.col("weight")).sum())
            .get_column("expected")
        ]
        if effects.height
        else []
    )
    note = None
    if not view.published("resolved_link_records"):
        note = "The links between companies have not been read from filings yet."
    elif not paths:
        note = "No filing known at this moment links another company to your holdings."
    return models.Exposure(
        as_of=view.moment,
        kind="impact" if impact else "baseline",
        sources=[
            models.ExposureSource(
                company=named[cik],
                reach=reach[cik].share,
                paths=sorted(paths[cik], key=lambda path: -path.weight),
                next_event=releases.get(cik),
                expected=expected.get(cik),
            )
            for cik in chosen
        ],
        channels=predicted.channel_effects(view, effects),
        favorable=sum(value for value in by_event if value > 0) if impact else None,
        unfavorable=sum(value for value in by_event if value < 0) if impact else None,
        note=note,
    )


@dataclass(frozen=True)
class _Exposure:
    relation: models.UpdateRelation
    share: float
    via: models.Company | None = None
    role: models.LinkRole | None = None


def _exposures(view: View, holdings: models.Holdings) -> dict[int, _Exposure]:
    """How the user's companies and the companies linked to the holdings relate to the portfolio,
    and the share of its 1-day Baseline range each can move (models.Urgency)."""
    shares = {position.cik: position.shares for position in holdings.holdings}
    links = links_of(view, list(shares))
    linked = {link.company.cik for held in links.values() for link in held if link.company}
    prices = {
        row["cik"]: row
        for row in view.prices([*shares, *holdings.watchlist, *linked]).iter_rows(named=True)
    }
    values = {cik: count * prices[cik]["close"] for cik, count in shares.items() if cik in prices}
    total = sum(values.values())
    portfolio_day = _day_half_width(portfolio_ranges_at(view, values, horizons=(1,))[0])

    def scale(cik: int) -> float:
        """The company's 1-day range over the portfolio's, 1 when either is unknown."""
        own_day = _day_half_width(company_ranges(prices.get(cik))[0])
        if own_day is None or portfolio_day is None:
            return 1.0
        return own_day / portfolio_day

    def weight(cik: int) -> float:
        if cik in values and total > 0:
            return values[cik] / total
        return 1 / len(shares)

    result = {cik: _Exposure("holding", weight(cik) * scale(cik)) for cik in shares}
    for cik in holdings.watchlist:
        result.setdefault(cik, _Exposure("watchlist", scale(cik) / (len(shares) + 1)))
    through: dict[int, list[tuple[float, int, models.LinkRole]]] = defaultdict(list)
    for held, held_links in links.items():
        for link in held_links:
            if link.company is not None and link.company.cik not in result:
                through[link.company.cik].append(
                    (link.weight * result[held].share, held, link.role)
                )
    companies = view.companies(list(shares))
    for cik, paths in through.items():
        _, held, role = max(paths)
        result[cik] = _Exposure(
            "linked", sum(path[0] for path in paths), via=companies[held], role=role
        )
    return result


def _day_half_width(ranges: Sequence[models.Range]) -> float | None:
    """The half-width of the 1-day 80% range among `ranges`."""
    return next(
        (item.upper for item in ranges if item.horizon_days == 1 and item.coverage == 0.8), None
    )
