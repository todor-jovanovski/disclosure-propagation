"""Tests of the Predictive track's feature tables, including the leakage tests: a row computed from
the data known at its Knowledge time equals the row computed from all data, and an Event's features
come only from rows known strictly before its cutoff."""

from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl
import pytest

from disprop.config import Settings
from disprop.forecast.features import (
    COMPANY_FEATURES,
    EVENT_FEATURES,
    REGIME_FEATURES,
    company_features,
    event_features,
    regime_features,
)
from disprop.pipeline import Context, Registry, Runner, Step
from disprop.raw import RawStore
from disprop.steps.events import EVENT_FILINGS_SCHEMA, EVENTS
from disprop.tables import Tables

EASTERN = ZoneInfo("America/New_York")
HOLIDAYS = {date(2026, 7, 3), date(2026, 9, 7), date(2026, 11, 26)}
EARLY_CLOSE = date(2026, 11, 27)


def et(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=EASTERN).astimezone(UTC)


def make_sessions() -> pl.DataFrame:
    """Weekdays from July to mid-December 2026 without holidays, closing early on 27 November."""
    days = [date(2026, 7, 1) + timedelta(days=offset) for offset in range(170)]
    sessions = [day for day in days if day.weekday() < 5 and day not in HOLIDAYS]
    return pl.DataFrame(
        {
            "session": sessions,
            "open_at": [et(day, 9, 30) for day in sessions],
            "close_at": [et(day, 13 if day == EARLY_CLOSE else 16) for day in sessions],
        },
        schema={
            "session": pl.Date,
            "open_at": pl.Datetime("us", "UTC"),
            "close_at": pl.Datetime("us", "UTC"),
        },
    )


SESSIONS = make_sessions()
S = SESSIONS.get_column("session").to_list()


def company_inputs() -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """The Universe, daily returns and abnormal returns of four companies.

    Company 1 trades every session. Company 2 enters the Universe on its 11th session, skips a
    session (so the next return spans two), has a likely bad print, and its SIC code is backfilled
    for its first 50 sessions. Company 3 trades only the last 39 sessions. Company 4 is the largest.
    """
    rng = np.random.default_rng(7)
    universe, returns, abnormal = [], [], []
    specs = {
        1: ("a", 1e9, "3674"),
        2: ("b", 5e8, "2834"),
        3: ("c", 2e9, "4911"),
        4: ("d", 1e10, "6022"),
    }
    for cik, (security, cap, sic) in specs.items():
        days = S[-39:] if cik == 3 else [day for day in S if not (cik == 2 and day == S[30])]
        for index, day in enumerate(days):
            ret = float(rng.normal(0, 0.02 * cik))
            gap = 1 if cik == 2 and day == S[31] else 0
            universe.append(
                {
                    "cik": cik,
                    "session": day,
                    "security": security,
                    "ret": None if index == 0 else ret,
                    "dollar_volume": 1e6 * cik * (1 + index % 5),
                    "market_cap": cap * (1 + index / 100),
                    "sic": sic,
                    "sic_backfilled": cik == 2 and index < 50,
                    "in_universe": not (cik == 2 and index < 10),
                }
            )
            returns.append(
                {
                    "security": security,
                    "session": day,
                    "ret": None if index == 0 else ret,
                    "gap": None if index == 0 else gap,
                    "suspect": cik == 2 and index == 40,
                }
            )
            abnormal.append(
                {
                    "security": security,
                    "session": day,
                    "beta": 0.5 * cik,
                    "ar_market": None if index == 0 else ret - 0.001 * cik,
                }
            )
    return pl.DataFrame(universe), pl.DataFrame(returns), pl.DataFrame(abnormal)


UNIVERSE, RETURNS, ABNORMAL = company_inputs()


def features_of(frame: pl.DataFrame, cik: int, day: date) -> dict:
    return frame.filter(pl.col("cik") == cik, pl.col("session") == day).row(0, named=True)


def window(cik: int, day: date, column: str, frame: pl.DataFrame) -> np.ndarray:
    """A company's one-session values of a column over the 60 sessions through a day."""
    sessions = S[S.index(day) - 59 : S.index(day) + 1]
    rows = (
        frame.join(UNIVERSE.select("cik", "security").unique(), on="security")
        .join(RETURNS.select("security", "session", "gap", "suspect"), on=["security", "session"])
        .filter(
            pl.col("cik") == cik,
            pl.col("session").is_in(sessions),
            pl.col("gap") == 0,
            ~pl.col("suspect"),
        )
    )
    return rows.get_column(column).to_numpy()


def test_company_volatility_and_liquidity_use_one_session_returns_over_60_sessions() -> None:
    features = company_features(UNIVERSE, RETURNS, ABNORMAL, SESSIONS)
    day = S[-1]
    first = features_of(features, 1, day)
    returns = window(1, day, "ret", RETURNS)
    assert returns.size == 60
    assert first["total_vol_60"] == pytest.approx(np.std(returns, ddof=1))
    assert first["idiosyncratic_vol_60"] == pytest.approx(
        np.std(window(1, day, "ar_market", ABNORMAL), ddof=1)
    )
    traded = UNIVERSE.filter(pl.col("cik") == 1, pl.col("session").is_in(S[-60:]))
    rets = traded.get_column("ret").to_numpy()
    dollar_volumes = traded.get_column("dollar_volume").to_numpy()
    assert first["amihud_60"] == pytest.approx(np.mean(np.abs(rets) / dollar_volumes) * 1e6)
    assert first["log_dollar_volume_60"] == pytest.approx(np.log(np.mean(dollar_volumes)))
    assert first["beta"] == 0.5
    assert first["sector"] == "BusEq"

    # The session after a skipped one and the likely bad print are left out of company 2's window.
    day = S[60]
    second = features_of(features, 2, day)
    returns = window(2, day, "ret", RETURNS)
    assert returns.size == 57
    assert second["total_vol_60"] == pytest.approx(np.std(returns, ddof=1))

    # Company 3 has 38 returns, fewer than two thirds of a window, but a size.
    third = features_of(features, 3, S[-1])
    assert third["total_vol_60"] is None
    assert third["log_market_cap"] == pytest.approx(np.log(2e9 * 1.38))


def test_a_typical_move_is_the_mean_absolute_abnormal_return_with_recent_days_weighing_more() -> (
    None
):
    features = company_features(UNIVERSE, RETURNS, ABNORMAL, SESSIONS)

    def expected(security: str, day: date) -> float:
        moves = (
            ABNORMAL.join(RETURNS.drop("ret"), on=["security", "session"])
            .filter(
                pl.col("security") == security,
                pl.col("session") <= day,
                pl.col("gap") == 0,
                ~pl.col("suspect"),
            )
            .get_column("ar_market")
            .abs()
            .to_numpy()
        )
        # Half the weight for a return twenty sessions earlier.
        weights = 0.5 ** (np.arange(moves.size)[::-1] / 20)
        return float(np.average(moves, weights=weights))

    # Every one-session return counts, beyond the 60 sessions of the other windows too.
    for cik, security, day in ((1, "a", S[-1]), (2, "b", S[60]), (4, "d", S[90])):
        assert features_of(features, cik, day)["typical_move"] == pytest.approx(
            expected(security, day)
        )
    # A session without a usable return keeps the value of the one before it.
    misprinted = pl.col("suspect") | ((pl.col("security") == "a") & (pl.col("session") == S[90]))
    without = company_features(UNIVERSE, RETURNS.with_columns(misprinted), ABNORMAL, SESSIONS)
    before, on = (features_of(without, 1, day)["typical_move"] for day in (S[89], S[90]))
    assert on == before == features_of(features, 1, S[89])["typical_move"]
    # Known from the 40th return on, so never for company 3, which has 38.
    first = features.filter(pl.col("cik") == 1).sort("session").get_column("typical_move")
    assert first.is_not_null().to_list() == [index >= 40 for index in range(first.len())]
    assert features.filter(pl.col("cik") == 3).get_column("typical_move").is_null().all()


def test_company_rows_cover_the_universe_with_point_in_time_sectors_and_size_groups() -> None:
    features = company_features(UNIVERSE, RETURNS, ABNORMAL, SESSIONS)
    second = features.filter(pl.col("cik") == 2).sort("session")
    # Outside the Universe for its first 10 sessions, though its windows reach over them.
    assert second.get_column("session").min() == S[10]
    sectors = dict(second.select("session", "sector").rows())
    assert sectors[S[50]] == "Unknown"
    assert sectors[S[52]] == "Hlth"
    sizes = dict(features.filter(pl.col("session") == S[-1]).select("cik", "size_group").rows())
    assert sizes == {1: 2, 2: 1, 3: 2, 4: 3}


def test_company_rows_are_known_when_after_hours_trading_ends() -> None:
    features = company_features(UNIVERSE, RETURNS, ABNORMAL, SESSIONS)
    known = dict(features.filter(pl.col("cik") == 1).select("session", "known_at").rows())
    assert known[date(2026, 11, 25)] == et(date(2026, 11, 25), 20)
    assert known[EARLY_CLOSE] == et(EARLY_CLOSE, 17)


@pytest.mark.parametrize("cut", [S[45], S[70], EARLY_CLOSE])
def test_a_company_row_is_the_same_from_the_data_known_by_then(cut: date) -> None:
    full = company_features(UNIVERSE, RETURNS, ABNORMAL, SESSIONS)
    universe, returns, abnormal = (
        frame.filter(pl.col("session") <= cut) for frame in (UNIVERSE, RETURNS, ABNORMAL)
    )
    truncated = company_features(universe, returns, abnormal, SESSIONS)
    assert truncated.filter(pl.col("session") == cut).equals(full.filter(pl.col("session") == cut))


MARKET = pl.DataFrame(
    {
        "session": S,
        "ret": [None, *np.random.default_rng(3).normal(0, 0.01, len(S) - 1)],
        "gap": [None, *[0] * (len(S) - 1)],
        "suspect": [False] * len(S),
    }
)
VIX = pl.DataFrame({"date": S, "value": [15.0 + index / 10 for index in range(len(S))]})
K = 60


def event_filing(cik: int, day0: date, accepted: datetime) -> dict:
    return {"cik": cik, "day0": day0, "accepted_at": accepted}


EVENT_FILINGS = pl.DataFrame(
    [
        # After the close the evening before Day 0: counts from Day 0 through four sessions on.
        event_filing(1, S[K], et(S[K - 1], 16, 5)),
        # A second filing of the same Source and Day 0 is the same Event.
        event_filing(1, S[K], et(S[K], 8)),
        # Released two sessions before its filing: counts only once filed.
        event_filing(2, S[K], et(S[K + 2], 10)),
        # Filed after the close on its Day 0, before VIX's close: known with that session's row.
        event_filing(4, S[K + 1], et(S[K + 1], 16, 10)),
        # Filed after VIX's close: known only with the next session's row.
        event_filing(2, S[K + 1], et(S[K + 1], 16, 20)),
        # Not in the Universe.
        event_filing(99, S[K], et(S[K], 8)),
    ],
    schema={"cik": pl.Int64, "day0": pl.Date, "accepted_at": pl.Datetime("us", "UTC")},
)
UNIVERSE_MEMBERS = UNIVERSE.select("cik", "session", "in_universe")


def test_regime_rows_hold_vix_market_volatility_and_the_events_known_that_week() -> None:
    regime = regime_features(MARKET, VIX, EVENT_FILINGS, UNIVERSE_MEMBERS, SESSIONS)
    rows = {row["session"]: row for row in regime.iter_rows(named=True)}
    counts = [rows[S[K + offset]]["weekly_events"] for offset in range(-1, 8)]
    assert counts == [0, 1, 2, 4, 4, 4, 2, 0, 0]
    last = rows[S[-1]]
    assert last["vix"] == VIX.get_column("value")[-1]
    assert last["market_vol_20"] == pytest.approx(
        np.std(MARKET.get_column("ret").to_numpy()[-20:], ddof=1)
    )
    assert last["known_at"] == et(S[-1], 16, 15)
    assert rows[EARLY_CLOSE]["known_at"] == et(EARLY_CLOSE, 13, 15)
    # SPY's first session has no return, so its 20-session window needs 14 more.
    assert rows[S[13]]["market_vol_20"] is None
    assert rows[S[14]]["market_vol_20"] is not None


@pytest.mark.parametrize("offset", [0, 1, 2, 3])
def test_a_regime_row_is_the_same_from_the_data_known_by_then(offset: int) -> None:
    cut = S[K + offset]
    known_at = et(cut, 16, 15)
    full = regime_features(MARKET, VIX, EVENT_FILINGS, UNIVERSE_MEMBERS, SESSIONS)
    truncated = regime_features(
        MARKET.filter(pl.col("session") <= cut),
        VIX.filter(pl.col("date") <= cut),
        EVENT_FILINGS.filter(pl.col("accepted_at") < known_at),
        UNIVERSE_MEMBERS.filter(pl.col("session") <= cut),
        SESSIONS,
    )
    assert truncated.filter(pl.col("session") == cut).equals(full.filter(pl.col("session") == cut))


def disclosure(
    cik: int,
    accession: str,
    accepted: datetime,
    day0: date,
    *,
    event_class: str = "earnings",
    filing_lag: int = 0,
) -> dict:
    return {
        "cik": cik,
        "accession": accession,
        "event_class": event_class,
        "material_kinds": [] if event_class == "earnings" else ["exit_costs"],
        "accepted_at": accepted,
        "filing_lag": filing_lag,
        "day0": day0,
    }


DISCLOSURES = pl.DataFrame(
    [
        # Released after the close: the evening's rows are not known yet.
        disclosure(1, "after-close", et(S[K - 1], 16, 5), S[K]),
        # Released after VIX's close: that session's regime row is known, its company row not.
        disclosure(1, "after-vix", et(S[K + 5], 16, 30), S[K + 6]),
        # Released before the open: the evening's rows are known.
        disclosure(4, "before-open", et(S[K], 7), S[K]),
        # Released two sessions before its filing: the state before its Day 0's open.
        disclosure(2, "pre-filed", et(S[K + 10], 11), S[K + 8], filing_lag=2),
        # A Material Event that an earnings release joined later.
        disclosure(4, "material", et(S[K + 12], 12), S[K + 12], event_class="material"),
        disclosure(4, "joined", et(S[K + 12], 18), S[K + 13]),
        # Filed on a Saturday, and on an early close's afternoon, the day before Thanksgiving.
        disclosure(1, "saturday", et(date(2026, 11, 21), 10), date(2026, 11, 23)),
        disclosure(4, "early-close", et(EARLY_CLOSE, 14), date(2026, 11, 30)),
        disclosure(2, "pre-holiday", et(date(2026, 11, 25), 8), date(2026, 11, 25)),
    ],
    schema_overrides={"accepted_at": pl.Datetime("us", "UTC"), "filing_lag": pl.Int32},
)
EVENTS_FRAME = DISCLOSURES.filter(pl.col("accession") != "joined").select(
    "cik", pl.col("accession").alias("event_id"), pl.col("accepted_at").alias("first_accepted_at")
)


def event_rows() -> dict[str, dict]:
    company = company_features(UNIVERSE, RETURNS, ABNORMAL, SESSIONS)
    regime = regime_features(MARKET, VIX, EVENT_FILINGS, UNIVERSE_MEMBERS, SESSIONS)
    features = event_features(EVENTS_FRAME, DISCLOSURES, company, regime, SESSIONS)
    return {row["event_id"]: row for row in features.iter_rows(named=True)}


def state_sessions(row: dict, cik: int) -> tuple[date, date]:
    """The sessions of the company row and the regime row an Event's features came from."""
    company = company_features(UNIVERSE, RETURNS, ABNORMAL, SESSIONS)
    regime = regime_features(MARKET, VIX, EVENT_FILINGS, UNIVERSE_MEMBERS, SESSIONS)
    company_day = company.filter(
        pl.col("cik") == cik, pl.col("total_vol_60") == row["total_vol_60"]
    ).get_column("session")[0]
    regime_day = regime.filter(pl.col("vix") == row["vix"]).get_column("session")[0]
    return company_day, regime_day


def test_events_take_the_latest_rows_known_strictly_before_their_cutoff() -> None:
    rows = event_rows()
    assert all(row["known_at"] < row["cutoff"] for row in rows.values())
    assert state_sessions(rows["after-close"], 1) == (S[K - 2], S[K - 2])
    assert state_sessions(rows["after-vix"], 1) == (S[K + 4], S[K + 5])
    assert state_sessions(rows["before-open"], 4) == (S[K - 1], S[K - 1])
    pre_filed = rows["pre-filed"]
    assert pre_filed["cutoff"] == et(S[K + 8], 9, 30)
    assert state_sessions(pre_filed, 2) == (S[K + 7], S[K + 7])
    assert rows["after-close"]["weekly_events"] == 0


def test_events_are_described_as_their_first_disclosure_showed_them() -> None:
    rows = event_rows()
    assert rows["material"]["event_class"] == "material"
    assert rows["material"]["material_kinds"] == ["exit_costs"]
    assert rows["pre-filed"]["filing_lag"] == 2
    assert {key: rows[key]["time_of_day"] for key in rows} == {
        "after-close": "after_close",
        "after-vix": "after_close",
        "before-open": "before_open",
        "pre-filed": "during_session",
        "material": "during_session",
        "saturday": "closed_day",
        "early-close": "after_close",
        "pre-holiday": "before_open",
    }
    calendar = {
        key: (rows[key]["weekday"], rows[key]["month"], rows[key]["pre_holiday"])
        for key in ("pre-holiday", "early-close", "saturday")
    }
    assert calendar == {
        "pre-holiday": (3, 11, True),
        "early-close": (1, 11, False),
        "saturday": (1, 11, False),
    }


def registry_inputs() -> list[Step]:
    """Stand-ins for the steps that produce the feature steps' inputs, written by the test."""
    names = (
        "sessions",
        "universe",
        "daily_returns",
        "abnormal_returns",
        "securities",
        "fred_series",
        "event_filings",
        "disclosures",
        "disclosure_screens",
        "disclosure_classes",
    )
    return [Step(name, "1", lambda *_: pl.DataFrame(), lambda _: []) for name in names]


def write(tables: Tables, dataset: str, partition: str, frame: pl.DataFrame) -> None:
    tables.write(dataset, partition, frame, fingerprint="test")


def test_the_feature_steps_read_only_what_they_declare(tmp_path: Path) -> None:
    context = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    tables = context.tables
    corpus = context.settings.corpus
    write(tables, "sessions", "all", SESSIONS)
    write(tables, "universe", "all", UNIVERSE)
    write(
        tables,
        "daily_returns",
        "all",
        pl.concat(
            [RETURNS, MARKET.with_columns(pl.lit("spy").alias("security")).select(RETURNS.columns)]
        ),
    )
    write(tables, "abnormal_returns", "all", ABNORMAL)
    write(
        tables,
        "securities",
        "all",
        pl.DataFrame({"security": ["a", "b", "c", "d", "spy"], "is_market": [False] * 4 + [True]}),
    )
    write(
        tables,
        "fred_series",
        "2026-12-01",
        VIX.select(pl.lit("VIXCLS").alias("series"), "date", "value"),
    )
    accepted = et(S[K - 1], 16, 5)
    filing = {
        "cik": 1,
        "accession": "0000000001-26-000001",
        "event_class": "earnings",
        "material_kinds": [],
        "needs_classification": False,
        "items": ["2.02", "9.01"],
        "accepted_at": accepted,
        "event_date": S[K - 1],
        "filing_lag": 0,
        "day0": S[K],
        "day0_basis": "acceptance",
        "window_end": S[K],
    }
    write(tables, "event_filings", "all", pl.DataFrame([filing], schema=EVENT_FILINGS_SCHEMA))
    write(
        tables,
        "disclosures",
        corpus,
        pl.DataFrame({"cik": [1], "accession": [filing["accession"]], "form": ["8-K"]}),
    )
    write(
        tables,
        "disclosure_screens",
        filing["accession"],
        pl.DataFrame(
            {
                "cik": [1],
                "accession": [filing["accession"]],
                "form": ["8-K"],
                "accepted_at": [accepted],
                "stated_date": [S[K - 1]],
            },
            schema_overrides={"accepted_at": pl.Datetime("us", "UTC")},
        ),
    )
    runner = Runner(
        Registry([*registry_inputs(), EVENTS, COMPANY_FEATURES, REGIME_FEATURES, EVENT_FEATURES]),
        context,
    )
    runner.run("events")
    runner.run("company_features")
    runner.run("regime_features")
    runner.run("event_features")

    assert (
        tables.read("company_features", ["2026"]).height
        == company_features(UNIVERSE, RETURNS, ABNORMAL, SESSIONS).height
    )
    assert tables.read("company_features", ["2016"]).height == 0
    (event,) = tables.read("event_features", [corpus]).iter_rows(named=True)
    assert event["event_id"] == filing["accession"]
    assert event["known_at"] == et(S[K - 2], 20)
    # A change in one year's rows recomputes that year's company features and none before them;
    # the year after, once it has begun, reads them too.
    assert runner.run("company_features").computed == []
    newcomer = UNIVERSE.filter(pl.col("cik") == 4).with_columns(pl.lit(5, pl.Int64).alias("cik"))
    write(tables, "universe", "all", pl.concat([UNIVERSE, newcomer]))
    computed = runner.run("company_features").computed
    assert [year for year in computed if year <= "2026"] == ["2026"]
