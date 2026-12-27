"""Pair features and past outcomes, with their leakage tests: a row computed from what was known at
its Event equals the row computed from everything."""

from datetime import UTC, date, datetime, timedelta

import numpy as np
import polars as pl
import pytest

from disprop.baseline_networks import pair_correlations
from disprop.forecast.pair_features import (
    COMPANY_COLUMNS,
    PAIR_FEATURES_SCHEMA,
    evidence_history,
    open_link_counts,
    pair_features,
    target_mentions,
    unnamed_shares,
)
from disprop.forecast.past_outcomes import PAST_EVENTS, past_outcomes
from disprop.network import validity_periods
from disprop.outcomes import OUTCOMES_SCHEMA
from disprop.pairs import confirmed_delistings
from disprop.pipeline import Runner
from disprop.preregistration import NotFrozenError
from disprop.steps.links import UNNAMED_SCHEMA
from disprop.steps.networks import correlation_partners
from tests.forecast_store import CORPUS


def at(year: int, month: int = 1, day: int = 1) -> datetime:
    return datetime(year, month, day, tzinfo=UTC)


NO_DELISTINGS = confirmed_delistings(
    pl.DataFrame(
        schema={"cik": pl.Int64(), "form": pl.String(), "accepted_at": pl.Datetime("us", "UTC")}
    )
)


def test_open_links_are_counted_at_each_moment_until_a_delisting_is_confirmed() -> None:
    periods = pl.DataFrame(
        {
            "a_cik": [1, 1, 2, 1],
            "b_cik": [2, 3, 3, None],
            "valid_from": [at(2020), at(2020, 6), at(2021), at(2020)],
            "valid_to": [at(2021), at(2023), at(2023), at(2023)],
        },
        schema_overrides={"valid_from": pl.Datetime("us", "UTC"),
                          "valid_to": pl.Datetime("us", "UTC")},
    )  # fmt: skip
    delistings = pl.DataFrame(
        {"cik": [3], "notice": [at(2021, 12)], "confirmed_at": [at(2022, 3)]}
    ).cast({"notice": pl.Datetime("us", "UTC"), "confirmed_at": pl.Datetime("us", "UTC")})
    moments = [at(2019), at(2020, 7), at(2021), at(2022, 2), at(2022, 4)]
    firms = pl.DataFrame({"cik": [1] * 5, "moment": moments}).cast(
        {"moment": pl.Datetime("us", "UTC")}
    )

    counts = open_link_counts(firms, periods, delistings)

    # The Link to 2 ends as 2021 starts, that to 3 only once its delisting is confirmed, and the
    # Link to an External entity never counts.
    assert counts.to_list() == [0, 2, 1, 1, 0]


def test_a_links_age_and_reports_run_from_its_first_evidence() -> None:
    evidence = pl.DataFrame(
        {"link_id": ["x", "x", "y"], "accepted_at": [at(2021), at(2020), at(2020, 3)]}
    )
    history = evidence_history(evidence).filter(pl.col("link_id") == "x")
    assert history.select("link_reports", "first_at").rows() == [(1, at(2020)), (2, at(2020))]


def test_the_unnamed_share_is_the_largest_customers_in_the_report() -> None:
    reports = pl.DataFrame(
        {"cik": [1, 1], "accession": ["r1", "r2"], "accepted_at": [at(2020), at(2021)]}
    )
    row = {"cik": 1, "accession": "r1", "accepted_at": at(2020), "passage": 1, "label": "A",
           "quote": "", "quote_verified": True, "role": "customer",
           "share_of": "revenue"}  # fmt: skip
    dependencies = pl.DataFrame(
        [
            {**row, "share": 12.0},
            {**row, "share": 21.0},
            {**row, "share": 60.0, "share_of": "receivables"},
            {**row, "share": 70.0, "role": "supplier"},
            {**row, "share": 80.0, "quote_verified": False},
        ],
        schema=UNNAMED_SCHEMA,
    )
    shares = unnamed_shares(reports, dependencies)
    assert shares.get_column("target_unnamed_share").to_list() == [21.0, 0.0]


def test_mentions_count_statements_known_at_the_release_apart() -> None:
    first, later = at(2022), at(2022, 1, 2)
    party = {"name": "Beta", "role": "customer", "key": "beta", "cik": 2}
    cards = pl.DataFrame(
        {
            "event_id": ["e"] * 4,
            "first_accepted_at": [first] * 4,
            "accession": ["a", "a", "b", "a"],
            "accepted_at": [first, first, later, first],
            "statement": [0, 1, 0, 2],
            # One statement names the company twice, one names none, one only an External entity.
            "counterparties": [[party, party], [], [party], [{**party, "cik": None}]],
        }
    )
    assert target_mentions(cards).rows() == [("e", 2, 1, 2)]


def test_pair_correlations_agree_with_the_correlation_network() -> None:
    rng = np.random.default_rng(3)
    sessions = [date(2020, 1, 1) + timedelta(days=index) for index in range(320)]
    market = rng.normal(size=320)
    returns = pl.DataFrame(
        [
            {"cik": cik, "session": session, "ret": float(market[index] * cik / 30 + noise)}
            for cik in range(1, 31)
            for index, (session, noise) in enumerate(
                zip(sessions, rng.normal(size=320), strict=True)
            )
        ]
    )
    calendar = pl.DataFrame({"session": [*sessions, sessions[-1] + timedelta(days=1)]})
    network = correlation_partners(returns, pl.DataFrame({"cik": [30], "day0": [sessions[300]]}))
    pairs = pl.DataFrame(
        {"source_cik": [30] * 29, "cik": list(range(1, 30)), "day0": [sessions[300]] * 29}
    )

    found = pair_correlations(returns, pairs, calendar)

    partners = found.filter("correlation_partner").sort("return_correlation", descending=True)
    assert partners.get_column("cik").to_list() == network.get_column("partner").to_list()
    assert partners.get_column("return_correlation").to_list() == pytest.approx(
        network.get_column("correlation").to_list()
    )
    # A Day 0 that has not traded yet has its window; one too early has none.
    edges = pairs.head(2).with_columns(
        pl.Series("day0", [sessions[-1] + timedelta(days=1), sessions[100]])
    )
    correlations = pair_correlations(returns, edges, calendar)
    assert correlations.get_column("return_correlation").is_null().to_list() == [False, True]
    assert correlations.get_column("correlation_partner").to_list()[1] is None


def _inputs(runner: Runner, until: datetime | None = None) -> dict:
    """What `pair_features` reads from the store, or only what was known by a moment."""
    tables = runner.context.tables

    def known(frame: pl.DataFrame, column: str) -> pl.DataFrame:
        return frame if until is None else frame.filter(pl.col(column) <= until)

    universe = tables.read("universe")
    company = tables.read("company_features").join(
        universe.select("cik", "session", pl.col("sic").str.slice(0, 3).alias("sic3")),
        on=["cik", "session"],
    )
    evidence = known(tables.read("link_evidence"), "accepted_at")
    reports = known(tables.read("annual_reports"), "accepted_at")
    no_ends = pl.DataFrame(schema={"cik": pl.Int64(), "ended_at": pl.Datetime("us", "UTC")})
    events = tables.read("events").rename({"first_accepted_at": "moment"})
    peers = tables.read("product_similarity")
    returns = universe.select("cik", "session", "ret")
    if until is not None:
        peers = peers.filter(pl.col("as_of") < until.date())
        returns = returns.filter(pl.col("session") < until.date())
    return {
        "events": known(events, "moment")
        .select("event_id", "day0", "moment")
        .join(tables.read("event_features").select("event_id", "cutoff"), on="event_id"),
        "company": known(company, "known_at").select("cik", "known_at", "sic3", *COMPANY_COLUMNS),
        "links": (evidence, validity_periods(evidence, reports, no_ends)),
        "delistings": NO_DELISTINGS,
        "shares": unnamed_shares(
            reports, known(tables.read("unnamed_dependencies"), "accepted_at")
        ),
        "mentions": target_mentions(known(tables.read("shock_cards"), "accepted_at")),
        "returns": returns,
        "peers": peers,
        "calendar": tables.read("sessions"),
    }


def test_pair_features_use_only_what_was_known_at_the_event(forecast_runner: Runner) -> None:
    pairs = forecast_runner.context.tables.read("event_pairs")
    everything = pair_features(pairs, **_inputs(forecast_runner))
    for event_id in ("0000000006-02", "0000000015-14", "0000000020-23"):
        own = pairs.filter(pl.col("event_id") == event_id)
        moment = everything.filter(pl.col("event_id") == event_id).item(0, "moment")
        then = pair_features(own, **_inputs(forecast_runner, until=moment))
        assert then.height > 1
        assert then.equals(everything.filter(pl.col("event_id") == event_id))


def test_the_pair_features_step_describes_every_linked_pair(forecast_runner: Runner) -> None:
    tables = forecast_runner.context.tables
    features = tables.read("pair_features", [CORPUS])
    linked = tables.read("event_pairs", [CORPUS]).filter(pl.col("role") != "control")
    assert features.schema == pl.Schema(PAIR_FEATURES_SCHEMA)
    assert features.height == linked.height
    customer = features.filter(
        pl.col("source_cik") == 5, pl.col("role") == "customer", pl.col("moment") > at(2019)
    ).row(0, named=True)
    assert customer["cik"] == 6 and customer["supplier_dependency"] == "largest_customer"
    assert customer["revenue_share"] == 15.0 and customer["link_reports"] == 3
    # Company 6 has a Supplier, a Customer who also competes, and two other Competitors, and
    # reports two large customers without their names.
    assert customer["target_links"] == 5 and customer["target_unnamed_share"] == 21.0
    both = features.filter(pl.col("source_cik") == 6, pl.col("cik") == 7)
    assert set(both.get_column("role")) == {"customer", "competitor"}
    assert customer["same_sic3"] is False and customer["product_peer"] is False
    assert customer["link_age_days"] > 365 * 2.9


def _outcome(
    event_id: str, cik: int, role: str, move: float | None, qualified: bool = True
) -> dict:
    return {"event_id": event_id, "cik": cik, "role": role, "announcement_car": move,
            "qualified": qualified}  # fmt: skip


def test_past_moves_count_once_their_window_has_closed() -> None:
    # Company 1's Events, a week apart; the last starts before the one before it has closed.
    count = PAST_EVENTS + 3
    days = [at(2021) + timedelta(days=7 * index) for index in range(count)]
    cutoffs = [*days[:-1], days[-2] + timedelta(hours=1)]
    events = pl.DataFrame(
        {
            "event_id": [f"e{index:02d}" for index in range(count)],
            "source_cik": [1] * count,
            "cutoff": cutoffs,
            "closed_at": [cutoff + timedelta(hours=20) for cutoff in cutoffs],
        }
    )
    rows = []
    for index in range(count):
        event_id, sign = f"e{index:02d}", (-1) ** index
        rows.append(_outcome(event_id, 1, "source", sign * 0.01 * (index + 1)))
        rows.append(_outcome(event_id, 2, "customer", sign * 0.001 * (index + 1)))
        rows.append(_outcome(event_id, 2, "competitor", sign * 0.001 * (index + 1)))
        rows.append(_outcome(event_id, 3, "control", 0.5))
    outcomes = pl.DataFrame(rows, schema=OUTCOMES_SCHEMA)
    # Company 2 had an Event of its own during the second one.
    own = outcomes.select("event_id", "cik").with_columns(
        (pl.col("event_id") == "e01").alias("own_event")
    )

    industries = outcomes.select("event_id", "cik", pl.lit("367").alias("sic3")).unique()
    past = past_outcomes(outcomes, events, own, industries)

    def of(index: int, role: str) -> dict:
        return past.filter(event_id=f"e{index:02d}", role=role).row(0, named=True)

    assert set(past.get_column("role")) == {"source", "customer", "competitor"}
    first = of(0, "source")
    assert first["past_reaction"] is None and first["past_reactions"] == 0
    third = of(2, "source")
    assert third["past_reaction"] == pytest.approx(0.015) and third["past_reactions"] == 2
    customer = of(3, "customer")
    # Events 0 and 2 count for the pair, once each though the company has two roles.
    assert customer["past_transfer"] == pytest.approx((0.001 + 0.003) / 2)
    assert customer["past_transfers"] == 2 and customer["past_reaction"] is None
    # Company 2 is the only Target of its industry, so the industry moved as it did.
    assert customer["industry_transfer"] == pytest.approx(customer["past_transfer"])
    assert of(3, "source")["industry_transfer"] is None
    # The last eight, and never one whose window is still open.
    last = of(count - 1, "source")
    kept = range(count - 2 - PAST_EVENTS, count - 2)
    assert last["past_reactions"] == PAST_EVENTS
    assert last["past_reaction"] == pytest.approx(np.mean([0.01 * (i + 1) for i in kept]))
    assert last["known_at"] < last["cutoff"]


def test_past_outcomes_wait_for_the_preregistration_tag(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from disprop import preregistration
    from disprop.forecast import past_outcomes as step

    monkeypatch.setattr(preregistration, "checkout", lambda: tmp_path_factory.mktemp("unfrozen"))
    with pytest.raises(NotFrozenError):
        step.PAST_OUTCOMES.compute(None, CORPUS)  # type: ignore[arg-type]
