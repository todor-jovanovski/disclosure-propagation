"""A small pipeline store for the API's tests: three companies over 2021-2022.

Alpha (cik 1) reports each quarter and holds a full history; the morning after its July 2022
release it files exit costs, which join the release's Event. Beta (cik 2) is renamed and changes its
ticker on 1 June 2022, files a Material Event, and an officer change that still awaits
classification. Gamma (cik 3) lists on 1 March 2022, so its history is short; it files a 6-K
release, classified as an Earnings Event, and its shares stop trading in October 2022 on a
delisting notice, which five sessions without a trade confirm, a month before its deregistration.

The model steps' tables: Alpha's and Beta's annual reports of 2021 and 2022 are read for Links.
Beta supplies Alpha, both say so each year; Alpha names Acme Supplies, an External entity, as a
supplier only in 2021, and Gamma as a competitor from 2022. Alpha's July 2022 Event has a Shock
card from both its disclosures, with Novelty judged over the two.

Headlines: Alpha's in June, one the morning after its July release, inside that Event's
Announcement window, and one in late November, after every moment the tests ask about; Beta's in
September.
"""

from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import polars as pl

from disprop.delistings import delistings
from disprop.forecast.product import IMPACT_FORECASTS_SCHEMA
from disprop.headlines import COMPANY_HEADLINES_SCHEMA
from disprop.implied_moves import IMPLIED_MOVES_SCHEMA
from disprop.network import link_evidence
from disprop.sources.alpaca import NEWS_SCHEMA
from disprop.steps.annual_reports import ANNUAL_REPORTS_SCHEMA
from disprop.steps.baseline import BASELINE_COVERAGE_SCHEMA
from disprop.steps.cards import SHOCK_CARDS_SCHEMA
from disprop.steps.classification import CLASSES_SCHEMA
from disprop.steps.context_feeds import UPCOMING_SCHEMA
from disprop.steps.disclosures import SCREENS_SCHEMA
from disprop.steps.events import EVENT_FILINGS_SCHEMA
from disprop.steps.figures import GUIDANCE_SCHEMA, RELEASE_KINDS_SCHEMA, REPORTED_FIGURES_SCHEMA
from disprop.steps.links import UNNAMED_SCHEMA
from disprop.steps.resolution import RESOLVED_SCHEMA
from disprop.steps.statements import SHOCK_STATEMENTS_SCHEMA, UNMASKED_QUOTES_SCHEMA
from disprop.tables import Tables

FIRST, LAST = date(2021, 1, 4), date(2022, 12, 30)
# The exchange calendar runs a year past the prices, as the real one does.
CALENDAR_END = date(2023, 12, 29)
GAMMA_LISTED = date(2022, 3, 1)
BETA_RENAMED = date(2022, 6, 1)
SIGMA = 0.02
MULTIPLIERS = {"q80_1d": 1.2, "q95_1d": 1.9, "q80_5d": 1.25, "q95_5d": 2.0}
ALPHA_EXIT_COSTS = "0000000001-90"
ALPHA_JULY_RELEASE = "0000000001-06"
BETA_EXIT_COSTS = "0000000002-90"
BETA_OFFICER_CHANGE = "0000000002-91"
GAMMA_SIX_K = "0000000003-60"
GAMMA_NOTICE = date(2022, 10, 3)
GAMMA_DEREGISTERED = date(2022, 11, 1)
# Annual reports read for Links: (cik, accession, accepted).
REPORTS = [
    (1, "0000000001-21-k", date(2021, 2, 19)),
    (2, "0000000002-21-k", date(2021, 3, 1)),
    (1, "0000000001-22-k", date(2022, 2, 18)),
    (2, "0000000002-22-k", date(2022, 3, 1)),
]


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
        days = [day for day in sessions() if cik != 3 or GAMMA_LISTED <= day <= GAMMA_NOTICE]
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


def _disclosure_screens() -> pl.DataFrame:
    row = {
        "cik": 3,
        "accession": GAMMA_SIX_K,
        "form": "6-K",
        "accepted_at": at(date(2022, 8, 10), 12),
        "screen": "earnings_event",
        "passed": True,
        "matches": ["quarter", "revenue"],
        "stated_date": date(2022, 8, 9),
    }
    return pl.DataFrame([row], schema=SCREENS_SCHEMA)


def delisting_filings() -> pl.DataFrame:
    """Gamma's notice and deregistration, and those of notes that Alpha retired while its shares
    traded on."""
    return pl.DataFrame(
        {
            "cik": [3, 3, 1, 1],
            "form": ["25-NSE", "15-12B"] * 2,
            "accepted_at": [
                at(GAMMA_NOTICE, 14),
                at(GAMMA_DEREGISTERED, 14),
                at(date(2022, 4, 4), 14),
                at(date(2022, 4, 18), 14),
            ],
        }
    )


def _record(
    report: int, counterparty: str, role: str, cik: int | None, **attributes: object
) -> dict[str, object]:
    filer, accession, accepted = REPORTS[report]
    return {
        "cik": filer,
        "accession": accession,
        "accepted_at": at(accepted, 21),
        "passage": 1,
        "counterparty": counterparty,
        "role": role,
        "flow": "goods" if role != "competitor" else "not_applicable",
        "revenue_share": None,
        "supplier_dependency": "mentioned" if role != "competitor" else "not_applicable",
        "customer_dependency": "mentioned" if role != "competitor" else "not_applicable",
        "specificity": "unknown" if role != "competitor" else "not_applicable",
        "prominence": "listed" if role == "competitor" else "not_applicable",
        "quote": f"{counterparty} is our {role}.",
        "counterparty_key": counterparty.lower().removesuffix(" inc."),
        "counterparty_cik": cik,
        "resolution": "chosen" if cik else "no_candidates",
        "candidates": 1,
        "match": "exact" if cik else None,
        **attributes,
    }


def _resolved_link_records() -> dict[str, pl.DataFrame]:
    records = [
        _record(0, "Beta", "supplier", 2, customer_dependency="sole_source"),
        _record(0, "Acme Supplies Inc.", "supplier", None),
        _record(
            1, "Alpha", "customer", 1, supplier_dependency="largest_customer", revenue_share=30.0
        ),
        _record(2, "Beta", "supplier", 2, customer_dependency="limited_sources"),
        _record(2, "Gamma", "competitor", 3, prominence="principal"),
        _record(3, "Alpha", "customer", 1, supplier_dependency="significant_customer"),
    ]
    frame = pl.DataFrame(records, schema=RESOLVED_SCHEMA)
    return {
        accession: frame.filter(pl.col("accession") == accession) for _, accession, _ in REPORTS
    }


def _unnamed_dependencies() -> dict[str, pl.DataFrame]:
    row = {
        "cik": 1,
        "accession": REPORTS[2][1],
        "accepted_at": at(REPORTS[2][2], 21),
        "passage": 2,
        "role": "customer",
        "label": "Customer A",
        "share": 12.0,
        "share_of": "revenue",
        "quote": "Customer A accounted for 12% of our revenue.",
        "quote_verified": True,
    }
    return {
        accession: pl.DataFrame(
            [row] if accession == row["accession"] else [], schema=UNNAMED_SCHEMA
        )
        for _, accession, _ in REPORTS
    }


def _card_keys(accession: str) -> dict[str, object]:
    accepted = {
        ALPHA_JULY_RELEASE: at(date(2022, 7, 27), 21, 5),
        ALPHA_EXIT_COSTS: at(date(2022, 7, 28), 12),
    }
    return {"cik": 1, "accession": accession, "accepted_at": accepted[accession]}


def _shock_cards() -> pl.DataFrame:
    event = {
        "event_id": ALPHA_JULY_RELEASE,
        "event_class": "earnings",
        "release_kind": "scheduled_release",
        "day0": date(2022, 7, 28),
        "window_end": date(2022, 7, 28),
        "filing_lag": 0,
        "first_accepted_at": at(date(2022, 7, 27), 21, 5),
    }
    typed = {
        "quantity_direction": "up",
        "tone": "positive",
        "scope": "firm_specific",
        "timing": "realized",
        "magnitude": "major",
        "stated_change": "",
        "control_subtype": "not_applicable",
    }
    rows = [
        {
            **event,
            **_card_keys(ALPHA_JULY_RELEASE),
            **typed,
            "statement": 0,
            "channel": "demand",
            "subject": "[Brand 1] demand",
            "novelty": "changed",
            "quote": "[Company] saw record [Brand 1] demand from Beta.",
            "counterparties": [{"name": "Beta", "role": "customer", "key": "beta", "cik": 2}],
        },
        {
            **event,
            **_card_keys(ALPHA_EXIT_COSTS),
            **typed,
            "statement": 0,
            "channel": "idiosyncratic",
            "subject": "plant closure",
            "quantity_direction": "not_applicable",
            "tone": "negative",
            "novelty": "new",
            "quote": "[Company] will close its Ohio plant.",
            "counterparties": [],
        },
    ]
    return pl.DataFrame(rows, schema=SHOCK_CARDS_SCHEMA)


def _unmasked_quotes() -> dict[str, pl.DataFrame]:
    found = {
        **_card_keys(ALPHA_JULY_RELEASE),
        "statement": 0,
        "quote": "Alpha Corp saw record Widget demand from Beta.",
        "names": [
            {"placeholder": "[Company]", "name": "Alpha Corp"},
            {"placeholder": "[Brand 1]", "name": "Widget"},
        ],
    }
    # The exit costs' quote no longer reads back from the filing.
    lost = {**_card_keys(ALPHA_EXIT_COSTS), "statement": 0, "quote": None, "names": []}
    return {
        ALPHA_JULY_RELEASE: pl.DataFrame([found], schema=UNMASKED_QUOTES_SCHEMA),
        ALPHA_EXIT_COSTS: pl.DataFrame([lost], schema=UNMASKED_QUOTES_SCHEMA),
    }


def _figures() -> dict[str, dict[str, pl.DataFrame]]:
    keys = _card_keys(ALPHA_JULY_RELEASE)
    kinds = {
        **keys,
        "release_kind": "scheduled_release",
        "kind_quote": "Q2 results",
        "kind_verified": True,
    }
    figure = {
        **keys,
        "item": "eps_diluted_gaap",
        "period": "quarter",
        "period_end": date(2022, 6, 30),
        "value_text": "1.25",
        "value": 1.25,
        "scale": "units",
        "currency": "USD",
        "quote": "Diluted EPS | 1.25",
        "quote_verified": True,
        "value_found": True,
    }
    guidance = {
        **keys,
        "item": "revenue",
        "label": "[Brand 1] revenue",
        "horizon": "Q3 2022",
        "horizon_end": date(2022, 9, 30),
        "status": "given",
        "low_text": "4,300",
        "high_text": "4,500",
        "low": 4.3e9,
        "high": 4.5e9,
        "scale": "millions",
        "currency": "USD",
        "percent": False,
        "quote": "revenue of $4,300 to $4,500 million",
        "quote_verified": True,
        "values_found": True,
    }
    return {
        "release_kinds": {ALPHA_JULY_RELEASE: pl.DataFrame([kinds], schema=RELEASE_KINDS_SCHEMA)},
        "reported_figures": {
            ALPHA_JULY_RELEASE: pl.DataFrame([figure], schema=REPORTED_FIGURES_SCHEMA)
        },
        "guidance": {ALPHA_JULY_RELEASE: pl.DataFrame([guidance], schema=GUIDANCE_SCHEMA)},
    }


def _annual_reports() -> pl.DataFrame:
    rows = [
        {
            "cik": cik,
            "accession": accession,
            "form": "10-K",
            "accepted_at": at(accepted, 21),
            "report_date": None,
        }
        for cik, accession, accepted in REPORTS
    ]
    return pl.DataFrame(rows, schema=ANNUAL_REPORTS_SCHEMA)


# Headlines: (id, cik, published, headline).
HEADLINES = [
    (1, 1, at(date(2022, 6, 1), 13), "Alpha Corp names a new supplier"),
    (2, 1, at(date(2022, 7, 28), 11, 30), "Alpha Corp shares rise after its results"),
    (3, 2, at(date(2022, 9, 15), 14), "Beta Inc wins a contract"),
    (4, 1, at(date(2022, 11, 20), 13), "Alpha Corp opens a plant"),
]


def _headlines() -> dict[str, pl.DataFrame]:
    news = pl.DataFrame(
        [
            {"id": article, "created_at": published, "updated_at": published,
             "headline": headline, "summary": None, "url": f"https://example.com/{article}",
             "source": "fiscal.ai", "symbols": ["ALP" if cik == 1 else "BET"]}
            for article, cik, published, headline in HEADLINES
        ],
        schema=NEWS_SCHEMA,
    )  # fmt: skip
    about = pl.DataFrame(
        [
            {"id": article, "cik": cik, "symbol": "ALP" if cik == 1 else "BET",
             "created_at": published}
            for article, cik, published, _ in HEADLINES
        ],
        schema=COMPANY_HEADLINES_SCHEMA,
    )  # fmt: skip
    return {"headlines": news, "company_headlines": about}


# When the calendar was fetched, a week before Alpha's October release.
CALENDAR_FETCHED = at(date(2022, 10, 20), 10)


def _context_feeds() -> dict[str, pl.DataFrame]:
    """One calendar with consensus for Alpha's October release, and its Implied move; the next
    one, fetched two days before the release, moves its date and its estimate."""
    release = {"cik": 1, "symbol": "ALP", "release_date": date(2022, 10, 27),
               "time_of_day": "after_close", "fiscal_end": None, "eps_estimate": 1.1,
               "revenue_estimate": 4.0e9, "feed": "finnhub",
               "known_at": CALENDAR_FETCHED}  # fmt: skip
    later = {**release, "eps_estimate": 1.2, "known_at": CALENDAR_FETCHED + timedelta(days=5)}
    move = {"cik": 1, "symbol": "ALP", "release_date": date(2022, 10, 27),
            "expiry": date(2022, 10, 28), "strike": 50.0, "price": 50.0, "implied_move": 0.06,
            "known_at": CALENDAR_FETCHED}  # fmt: skip
    return {
        "earnings_dates": pl.DataFrame([release, later], schema=UPCOMING_SCHEMA),
        "option_moves": pl.DataFrame([move], schema=IMPLIED_MOVES_SCHEMA),
    }


def _baseline_coverage() -> pl.DataFrame:
    """Every session 100 ranges of each size resolve, of which the nominal share hold."""
    return pl.DataFrame(
        [
            {"resolved": day, "horizon": horizon, "coverage": coverage, "size_group": size,
             "ranges": 100, "covered": round(100 * coverage) + size - 2}
            for day in sessions()
            for horizon in (1, 5)
            for coverage in (0.8, 0.95)
            for size in (1, 2, 3)
        ],
        schema=BASELINE_COVERAGE_SCHEMA,
    )  # fmt: skip


def impact_forecasts() -> pl.DataFrame:
    """The forecasts of a store after the Predictive track: every session of 2022 a Source no one
    holds has an Event forecast to move ten made-up firms, four in five ranges holding; Alpha's
    July release, at the Release moment and at Post-reaction, for itself and for Beta, its
    Supplier; and in November one of Gamma's that reaches Alpha, still open for five sessions."""
    base = {
        "event_class": "earnings", "vix_tercile": 2, "size_group": 2, "model": "walk-forward 2022",
        "drivers": [{"feature": "vix", "group": "regime", "value": 21.0, "median": 0.001,
                     "width": 0.002}],
    }  # fmt: skip

    def forecast(event_id: str, source: int, cik: int, role: str, made: datetime, session: date,
                 resolves: date, expected: float, half: float, realized: float,
                 moment: str = "release",
                 outcome: str = "transfer") -> dict[str, object]:  # fmt: skip
        return {
            **base, "event_id": event_id, "source_cik": source, "cik": cik, "role": role,
            "moment": moment, "outcome": outcome, "known_at": made, "session": session,
            "resolved_at": close_at(resolves), "expected": expected,
            "lower_80": expected - half, "upper_80": expected + half,
            "lower_95": expected - 1.6 * half, "upper_95": expected + 1.6 * half,
            "realized": realized,
        }  # fmt: skip

    rows = [
        forecast(
            f"x-{day.isoformat()}", 90, 100 + firm, "supplier", at(day, 11), day, day, 0.0, 0.02,
            0.01 if firm < 8 else 0.03 * (-1) ** firm,
        )
        for day in sessions()
        if day.year == 2022
        for firm in range(10)
    ]  # fmt: skip
    made, day0 = at(date(2022, 7, 27), 21, 5), date(2022, 7, 28)
    reaction = {"outcome": "source_reaction"}
    rows += [
        forecast(ALPHA_JULY_RELEASE, 1, 1, "source", made, day0, day0, 0.03, 0.05, 0.02,
                 **reaction),
        forecast(ALPHA_JULY_RELEASE, 1, 2, "supplier", made, day0, day0, 0.01, 0.03, 0.015),
        forecast(ALPHA_JULY_RELEASE, 1, 2, "supplier", at(date(2022, 7, 29), 1), day0,
                 date(2022, 8, 4), 0.004, 0.06, -0.01, "post_reaction", "drift_5"),
        forecast(GAMMA_NOVEMBER, 3, 1, "competitor", at(date(2022, 11, 14), 21, 10),
                 date(2022, 11, 15), date(2022, 11, 15), -0.02, 0.03, -0.01),
    ]  # fmt: skip
    return pl.DataFrame(rows, schema=IMPACT_FORECASTS_SCHEMA)


GAMMA_NOVEMBER = "0000000003-99"


def _model_tables() -> dict[str, dict[str, pl.DataFrame]]:
    """The model steps' tables, each by partition."""
    resolved = _resolved_link_records()
    classes = pl.DataFrame(
        [
            {
                "cik": 3,
                "accession": GAMMA_SIX_K,
                "form": "6-K",
                "accepted_at": at(date(2022, 8, 10), 12),
                "task": "earnings_event",
                "passed_screen": True,
                "decision": True,
                "quote": "results for the quarter",
                "quote_verified": True,
                "is_event": True,
            }
        ],
        schema=CLASSES_SCHEMA,
    )
    return {
        "disclosure_classes": {GAMMA_SIX_K: classes},
        "resolved_link_records": resolved,
        "link_evidence": {"all": link_evidence(pl.concat(resolved.values()))},
        "unnamed_dependencies": _unnamed_dependencies(),
        "shock_statements": {
            accession: pl.DataFrame(schema=SHOCK_STATEMENTS_SCHEMA)
            for accession in (ALPHA_JULY_RELEASE, ALPHA_EXIT_COSTS)
        },
        "shock_cards": {"development": _shock_cards()},
        "unmasked_quotes": _unmasked_quotes(),
        **_figures(),
    }


def build(root: Path, *, model_tables: bool = True, forecasts: bool = False) -> Tables:
    """Write the store under `root` and return it; without `model_tables`, as before the model
    steps' run, and with `forecasts`, as after the Predictive track's."""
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
        "disclosure_screens": _disclosure_screens(),
        "delistings": delistings(delisting_filings(), universe, _sessions()),
        "annual_reports": _annual_reports(),
    }
    for dataset, frame in {**frames, **_headlines(), **_context_feeds()}.items():
        tables.write(dataset, "all", frame, fingerprint="test")
    tables.write("baseline_coverage", "all", _baseline_coverage(), fingerprint="test")
    if model_tables:
        for dataset, partitions in _model_tables().items():
            for partition, frame in partitions.items():
                tables.write(dataset, partition, frame, fingerprint="test")
    if forecasts:
        tables.write("impact_forecasts", "all", impact_forecasts(), fingerprint="test")
    return tables
