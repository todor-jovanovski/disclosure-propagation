"""A small pipeline store for the Predictive track's tests: 24 companies over 2016-2021.

Company i supplies company i + 1, as its own annual report says each February, and competes with
company i + 2, as both say; every sixth company also competes with the one it supplies, which is
then its Target in two roles. Each company releases its results four times a year after the close
and files one Material Event a year two sessions after the fact. A release's Shock card says how
demand moved; the made-up outcomes follow it, with the same sign for a Supplier or Customer and the
opposite one for a Competitor, under noise as wide as the firm's own volatility. No outcome here
comes from a price.
"""

import shutil
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import polars as pl

from disprop.config import Settings
from disprop.delistings import DELISTINGS_SCHEMA, FINAL_RETURNS_SCHEMA
from disprop.drift_portfolios import EFFECTIVE_SPREADS_SCHEMA
from disprop.forecast.features import (
    COMPANY_FEATURES_SCHEMA,
    REGIME_FEATURES_SCHEMA,
    event_features,
)
from disprop.gold.corpus import SAMPLE_SCHEMA
from disprop.network import link_evidence
from disprop.outcomes import OUTCOMES_SCHEMA
from disprop.pipeline import Context, Runner
from disprop.product_similarity import PRODUCT_PEERS_SCHEMA
from disprop.raw import RawStore
from disprop.registry import build_registry
from disprop.steps.abnormal import FACTORS
from disprop.steps.annual_reports import ANNUAL_REPORTS_SCHEMA
from disprop.steps.cards import SHOCK_CARDS_SCHEMA
from disprop.steps.disclosures import DISCLOSURES_SCHEMA
from disprop.steps.events import EVENT_FILINGS_SCHEMA, EVENTS_SCHEMA
from disprop.steps.figures import RELEASE_KINDS_SCHEMA
from disprop.steps.links import UNNAMED_SCHEMA
from disprop.steps.resolution import RESOLVED_SCHEMA
from disprop.steps.sec import FILINGS_SCHEMA
from disprop.steps.statements import SHOCK_STATEMENTS_SCHEMA
from disprop.steps.surprises import GUIDANCE_CHANGES_SCHEMA, SURPRISE_MEASURES_SCHEMA
from disprop.steps.tone import FINBERT_TONE_SCHEMA
from disprop.tables import Tables

CORPUS = "full"
COMPANIES = range(1, 25)
FIRST, LAST = date(2016, 1, 4), date(2022, 3, 31)
YEARS = range(2017, 2022)
SECTORS = {"3674": "BusEq", "2834": "Hlth", "4911": "Utils"}


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), UTC)


def close_at(day: date) -> datetime:
    return at(day, 21)


DAYS = [FIRST + timedelta(days=offset) for offset in range((LAST - FIRST).days + 1)]
SESSIONS = [day for day in DAYS if day.weekday() < 5]


def session_after(day: date, sessions: int = 1) -> date:
    """The given number of sessions after a day."""
    return [session for session in SESSIONS if session > day][sessions - 1]


def _sic(cik: int) -> str:
    return list(SECTORS)[cik % 3]


def _volatility(cik: int) -> float:
    return 0.01 + 0.002 * (cik % 7)


def _panel(rng: np.random.Generator) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The Universe and the company features."""
    market = rng.normal(0, 0.01, len(SESSIONS))
    industry = {sic: rng.normal(0, 0.008, len(SESSIONS)) for sic in SECTORS}
    universe, features = [], []
    for cik in COMPANIES:
        volatility = _volatility(cik)
        returns = market + industry[_sic(cik)] + rng.normal(0, volatility, len(SESSIONS))
        close = 40 * np.exp(np.cumsum(returns) * 0.2)
        drift = np.exp(0.2 * np.sin(np.arange(len(SESSIONS)) / 90 + cik))
        for index, session in enumerate(SESSIONS):
            cap = float(close[index]) * 1e7 * (1 + cik % 9)
            universe.append(
                {"session": session, "cik": cik, "security": f"s{cik}",
                 "close": float(close[index]), "ret": float(returns[index]), "market_cap": cap,
                 "sic": _sic(cik), "sic_backfilled": False, "volume": 1000, "in_universe": True}
            )  # fmt: skip
            features.append(
                {"cik": cik, "session": session,
                 "known_at": close_at(session) + timedelta(hours=4), "security": f"s{cik}",
                 "log_market_cap": float(np.log(cap)), "size_group": 1 + cik % 3,
                 "sector": SECTORS[_sic(cik)], "beta": 0.8 + 0.02 * cik,
                 "total_vol_60": 1.2 * volatility * float(drift[index]),
                 "idiosyncratic_vol_60": volatility * float(drift[index]),
                 "typical_move": 0.8 * volatility * float(drift[index]),
                 "amihud_60": 0.01 * cik, "log_dollar_volume_60": 15 + 0.1 * cik}
            )  # fmt: skip
    return pl.DataFrame(universe), pl.DataFrame(features, schema=COMPANY_FEATURES_SCHEMA)


def _regime(rng: np.random.Generator) -> pl.DataFrame:
    vix = 18 + 6 * np.sin(np.arange(len(SESSIONS)) / 60) + rng.normal(0, 1, len(SESSIONS))
    return pl.DataFrame(
        {
            "session": SESSIONS,
            "known_at": [close_at(day) + timedelta(minutes=15) for day in SESSIONS],
            "vix": vix,
            "market_vol_20": vix / 1600,
            "weekly_events": rng.integers(1, 40, len(SESSIONS)),
        }
    ).cast(pl.Schema(REGIME_FEATURES_SCHEMA))


def _filed(cik: int, number: int, accepted: datetime, day0: date, **event: object) -> dict:
    accession = f"{cik:010d}-{number:02d}"
    lag = event.get("filing_lag", 0)
    return {
        "event_id": accession,
        "accession": accession,
        "cik": cik,
        "form": "8-K",
        "accepted_at": accepted,
        "first_accepted_at": accepted,
        "accessions": [accession],
        "event_class": "earnings",
        "needs_classification": False,
        "material_kinds": [],
        "items": ["2.02"],
        "event_date": accepted.date(),
        "filing_lag": 0,
        "day0": day0,
        "day0_basis": "event_date" if lag else "acceptance",
        "window_end": day0,
        **event,
    }


def _events() -> pl.DataFrame:
    """Four releases a year after the close, and a Material Event filed two sessions late."""
    rows = []
    for cik in COMPANIES:
        number = 0
        for year in YEARS:
            for month in (2, 5, 8, 11):
                released = session_after(date(year, month, 1 + cik % 20))
                rows.append(_filed(cik, number, at(released, 21, 5), session_after(released)))
                number += 1
            happened = session_after(date(year, 6, 1 + cik))
            filed = session_after(happened, 2)
            rows.append(
                _filed(cik, number, at(filed, 15), happened, event_class="material",
                       material_kinds=["exit_costs"], items=["2.05"], event_date=happened,
                       filing_lag=2, window_end=filed)
            )  # fmt: skip
            number += 1
    return pl.DataFrame(rows, schema_overrides={"material_kinds": pl.List(pl.String)})


def _annual_reports() -> pl.DataFrame:
    return pl.DataFrame(
        [
            {"cik": cik, "accession": f"{cik:010d}-k{year}", "form": "10-K",
             "accepted_at": at(date(year, 2, 20), 18), "report_date": date(year - 1, 12, 31)}
            for year in range(2016, 2022)
            for cik in COMPANIES
        ],
        schema=ANNUAL_REPORTS_SCHEMA,
    )  # fmt: skip


def _link_records(reports: pl.DataFrame) -> pl.DataFrame:
    rows = []
    for report in reports.iter_rows(named=True):
        cik, year = report["cik"], report["accepted_at"].year
        related = [("customer", cik + 1), ("competitor", cik + 2), ("competitor", cik - 2)]
        if cik % 6 == 0:
            related.append(("competitor", cik + 1))
        for role, other in related:
            if other not in COMPANIES:
                continue
            supply = role == "customer"
            rows.append(
                {"cik": cik, "accession": report["accession"],
                 "accepted_at": report["accepted_at"], "passage": 1,
                 "counterparty": f"Company {other}", "role": role,
                 "flow": "goods" if supply else "not_applicable",
                 # A Supplier states its Customer's share from its second report on.
                 "revenue_share": 10.0 + cik if supply and year > 2016 else None,
                 "supplier_dependency": "largest_customer" if supply else "not_applicable",
                 "customer_dependency": "mentioned" if supply else "not_applicable",
                 "specificity": "specific" if supply else "not_applicable",
                 "prominence": "not_applicable" if supply else "principal",
                 "quote": "quote", "counterparty_key": f"company {other}",
                 "counterparty_cik": other, "resolution": "chosen", "candidates": 1,
                 "match": "exact"}
            )  # fmt: skip
    return pl.DataFrame(rows, schema=RESOLVED_SCHEMA)


def _unnamed(report: dict) -> pl.DataFrame:
    """Every third company relies on two customers it does not name."""
    rows = [
        {"cik": report["cik"], "accession": report["accession"],
         "accepted_at": report["accepted_at"], "passage": 2, "role": "customer",
         "label": label, "share": share, "share_of": "revenue", "quote": "quote",
         "quote_verified": True}
        for label, share in (("Customer A", 21.0), ("Customer B", 12.0))
        if report["cik"] % 3 == 0
    ]  # fmt: skip
    return pl.DataFrame(rows, schema=UNNAMED_SCHEMA)


def demand(event_id: str) -> int:
    """How many more statements of an Event say demand rose than fell, from -3 to 3."""
    return int(np.random.default_rng(int(event_id.replace("-", ""))).integers(-3, 4))


def _cards(events: pl.DataFrame) -> pl.DataFrame:
    rows = []
    for event in events.iter_rows(named=True):
        moved = demand(event["event_id"])
        up = "up" if moved > 0 else "down"
        customer = event["cik"] + 1
        for number in range(abs(moved)):
            named = [{"name": f"Company {customer}", "role": "customer", "key": "c",
                      "cik": customer}]  # fmt: skip
            rows.append(
                {**event, "release_kind": "scheduled_release", "statement": number,
                 "channel": "demand", "subject": "orders", "quantity_direction": up,
                 "tone": "positive" if moved > 0 else "negative", "scope": "firm_specific",
                 "timing": "realized", "magnitude": "major" if number else "moderate",
                 "stated_change": "", "control_subtype": "not_applicable", "novelty": "new",
                 "quote": "quote", "counterparties": named if number == 0 else []}
            )  # fmt: skip
    return pl.DataFrame(rows).select(SHOCK_CARDS_SCHEMA.keys()).cast(pl.Schema(SHOCK_CARDS_SCHEMA))


def _tone(disclosure: dict) -> pl.DataFrame:
    """FinBERT hears how demand moved, less finely than the Shock card says it."""
    heard = float(np.sign(demand(disclosure["accession"])))
    tone = {**disclosure, "sentences": 10, "neutral": 5, "positive": 3, "negative": 2,
            "net_tone": 0.4 * heard, "positive_probability": 0.3 + 0.2 * heard,
            "negative_probability": 0.3 - 0.2 * heard}  # fmt: skip
    return pl.DataFrame([tone], schema=FINBERT_TONE_SCHEMA)


def _outcomes(events: pl.DataFrame, pairs: pl.DataFrame, rng: np.random.Generator) -> pl.DataFrame:
    sign = {"source": 1.5, "supplier": 1.0, "customer": 1.0, "competitor": -1.0, "control": 0.0}
    windows = {event["event_id"]: event for event in events.iter_rows(named=True)}
    measured = [(event_id, event["cik"], "source") for event_id, event in windows.items()]
    measured += pairs.select("event_id", "cik", "role").rows()
    rows = []
    moves: dict[tuple[str, int], tuple[float, np.ndarray]] = {}
    for event_id, cik, role in sorted(measured):
        volatility = _volatility(cik)
        # A company in two roles moves once.
        moved, noise = moves.setdefault(
            (event_id, cik),
            (sign[role] * demand(event_id) * 0.012, rng.standard_t(5, 4) * volatility),
        )
        rows.append(
            {"event_id": event_id, "cik": cik, "role": role, "security": f"s{cik}",
             "close_before": 40.0, "traded_day0": True, "qualified": cik != 13,
             "window_sessions": 1, "announcement_car": moved + noise[0], "announcement_days": 1,
             "day01_car": moved + noise[0] + noise[1],
             "drift_5": 0.5 * moved + 2.0 * noise[2], "drift_5_days": 5,
             "drift_20": 0.5 * moved + 4.0 * noise[3], "drift_20_days": 20,
             "ended_in_horizon": False}
        )  # fmt: skip
    return pl.DataFrame(rows, schema=OUTCOMES_SCHEMA)


def _product_peers(year: int) -> pl.DataFrame:
    """Companies an even distance apart are peers, in every month's network."""
    ends = [date(year, month, 1) - timedelta(days=1) for month in range(2, 13)]
    return pl.DataFrame(
        [
            {"as_of": as_of, "cik": low, "peer": high, "similarity": 0.3, "threshold": 0.2,
             "sic3_share": 0.3, "firms": len(COMPANIES)}
            for as_of in [*ends, date(year, 12, 31)]
            for low in COMPANIES
            for high in range(low + 2, len(COMPANIES) + 1, 2)
        ],
        schema=PRODUCT_PEERS_SCHEMA,
    )  # fmt: skip


def _write_prices(write: Callable[..., None], universe: pl.DataFrame, rng: np.random.Generator):
    """What outcomes computed from prices read: placebos measure real windows of these returns,
    which know nothing of any shock."""
    market = rng.normal(0, 0.01, len(SESSIONS))
    returns = universe.select("security", "session", "close", "ret").with_columns(
        pl.lit(0, pl.Int32).alias("gap"), pl.lit(False).alias("suspect")
    )
    index = pl.DataFrame(
        {"security": "market", "session": SESSIONS, "close": 100.0, "ret": market, "gap": 0,
         "suspect": False},
        schema=returns.schema,
    )  # fmt: skip
    write("daily_returns", pl.concat([returns, index]), "all")
    names = [*(f"s{cik}" for cik in COMPANIES), "market"]
    write(
        "securities",
        pl.DataFrame({"security": names, "is_market": [name == "market" for name in names]}),
        "all",
    )
    factors = {name: rng.normal(0, 0.004, len(SESSIONS)) for name in FACTORS[1:]}
    write(
        "french_factors",
        pl.DataFrame({"date": SESSIONS, "rf": 0.0, "mkt_rf": market, **factors}),
        "all",
    )
    write("final_returns", pl.DataFrame(schema=FINAL_RETURNS_SCHEMA), "all")
    write("effective_spreads", pl.DataFrame(
        {"security": ["s1"], "month": [date(2017, 1, 1)], "spread": [0.001], "pairs": [20]},
        schema=EFFECTIVE_SPREADS_SCHEMA), "all")  # fmt: skip
    write("gold_sample", pl.DataFrame(schema=SAMPLE_SCHEMA), "all")


def _runner(root: Path) -> Runner:
    settings = Settings(_env_file=None, data_dir=root, corpus=CORPUS)  # type: ignore[call-arg]
    tables, raw = Tables(settings.tables_dir), RawStore(settings.raw_dir)
    return Runner(build_registry(), Context(settings=settings, tables=tables, raw=raw))


def copied(runner: Runner, root: Path) -> Runner:
    """The runner's store in a folder of its own, for tests that write to it."""
    shutil.copytree(runner.context.settings.data_dir, root, dirs_exist_ok=True)
    return _runner(root)


def build(root: Path) -> Runner:
    """The store up to the outcomes, with its runner; Event pairs come from their own step."""
    runner = _runner(root)
    tables = runner.context.tables

    def write(dataset: str, frame: pl.DataFrame, partition: str = CORPUS) -> None:
        tables.write(dataset, partition, frame, "test")

    rng = np.random.default_rng(20)
    sessions = pl.DataFrame(
        {
            "session": SESSIONS,
            "open_at": [at(day, 14, 30) for day in SESSIONS],
            "close_at": [close_at(day) for day in SESSIONS],
        },
        schema={
            "session": pl.Date(),
            "open_at": pl.Datetime("us", "UTC"),
            "close_at": pl.Datetime("us", "UTC"),
        },
    )
    universe, company = _panel(rng)
    regime = _regime(rng)
    filed = _events()
    events = filed.select(EVENTS_SCHEMA.keys()).cast(pl.Schema(EVENTS_SCHEMA))
    write("sessions", sessions, "all")
    write("universe", universe, "all")
    write("company_features", company, "all")
    write("regime_features", regime, "all")
    write("events", events)
    write(
        "disclosures", filed.select(DISCLOSURES_SCHEMA.keys()).cast(pl.Schema(DISCLOSURES_SCHEMA))
    )
    write(
        "event_filings",
        filed.select(EVENT_FILINGS_SCHEMA.keys()).cast(pl.Schema(EVENT_FILINGS_SCHEMA)),
        "all",
    )
    write("event_features", event_features(events, filed, company, regime, sessions))
    _write_prices(write, universe, rng)
    write("filings", pl.DataFrame(schema=FILINGS_SCHEMA), "all")
    write("delistings", pl.DataFrame(schema=DELISTINGS_SCHEMA), "all")

    reports = _annual_reports()
    records = _link_records(reports)
    write("annual_reports", reports)
    write("link_evidence", link_evidence(records), "all")
    for report in reports.iter_rows(named=True):
        accession = report["accession"]
        write("resolved_link_records", records.filter(accession=accession), accession)
        write("unnamed_dependencies", _unnamed(report), accession)
    for year in YEARS:
        write("product_similarity", _product_peers(year), f"{CORPUS}-{year}")

    write("shock_cards", _cards(filed))
    for event in filed.iter_rows(named=True):
        accession = event["accession"]
        keys = {name: event[name] for name in ("cik", "accession", "accepted_at")}
        write("shock_statements", pl.DataFrame(schema=SHOCK_STATEMENTS_SCHEMA), accession)
        write("finbert_tone", _tone(keys), accession)
        if event["event_class"] == "material":
            continue
        kind = {
            **keys,
            "release_kind": "scheduled_release",
            "kind_quote": "",
            "kind_verified": True,
        }
        write("release_kinds", pl.DataFrame([kind], schema=RELEASE_KINDS_SCHEMA), accession)
        surprise = {**keys, "measure": "sue", "status": "computed",
                    "surprise": 0.5 * demand(accession)}  # fmt: skip
        measures = pl.DataFrame([surprise], schema=SURPRISE_MEASURES_SCHEMA)
        write("surprise_measures", measures, accession)
        write("guidance_changes", pl.DataFrame(schema=GUIDANCE_CHANGES_SCHEMA), accession)

    runner.run("event_pairs")
    pairs = tables.read("event_pairs", [CORPUS])
    write("outcomes", _outcomes(events, pairs.unique(["event_id", "cik", "role"]), rng))
    return runner
