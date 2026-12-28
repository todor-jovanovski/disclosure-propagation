"""Feature tables of the Predictive track (spec 11.2): companies and the market, and Events.

A row of the company and regime tables describes the state at one session's close and carries its
Knowledge time, `known_at`, when its last input became known. A daily bar's close is the official
closing price, but its volume counts trades until after-hours trading ends four hours after the
close, so a company row is known then; VIX is computed until 15 minutes after the close, so a regime
row is known then. A company's windows run over the sessions of its primary class, returns spanning
sessions without trades and likely bad prints left out.

An Event's features describe it as its first disclosure showed it, since a disclosure that joins
the Event later is not known at its Release moment (spec 4.2), and the Source's and the market's
state from the latest rows known strictly before its cutoff: the earlier of that disclosure's
acceptance and the open of its Day 0, before which the market cannot have known the Event. That
state serves every Prediction moment; the disclosure's own attributes (class, kinds, Filing lag and
time of day) are known only from the Release moment, and the calendar of Day 0 is known ahead for a
scheduled release.

The tables hold no outcome: past reactions, past Transfer and the Post-reaction prices join only
after the Pre-registration tag (spec 13), and the Shock card, Link and pair features once the
Research model's outputs exist.
"""

import math
from datetime import UTC, date, datetime, timedelta

import polars as pl

from disprop import checks
from disprop.baseline_ranges import size_groups
from disprop.pipeline import Context, Read, Step, latest_partition
from disprop.sectors import UNKNOWN_SECTOR, sector_expr
from disprop.steps.events import (
    EASTERN,
    EVENT_DISCLOSURE_INPUTS,
    corpus_event_disclosures,
    event_disclosure_reads,
)
from disprop.steps.prices import FIRST_BAR_DATE
from disprop.tables import Rows

# Sessions in a company's volatility and liquidity windows and in the market's volatility window.
COMPANY_WINDOW = 60
MARKET_WINDOW = 20
# A rolling measure needs observations on two thirds of its window's sessions.
MIN_SHARE = 2 / 3
# A return weighs half as much in a stock's typical move after this many later ones.
TYPICAL_MOVE_HALF_LIFE = 20.0
# Calendar days a year's partition reads before the year starts: more than a company window, and
# twelve half-lives of a typical move, past which a return weighs next to nothing in it.
LOOKBACK = timedelta(days=370)
# Sessions through the current one whose Events are counted, a trading week.
WEEK = 5
# After-hours trading, which a daily bar's volume counts, ends four hours after the close.
AFTER_HOURS = timedelta(hours=4)
# VIX is computed until 15 minutes after the stock market closes, then publishes its close.
VIX_CLOSE = timedelta(minutes=15)
VIX_SERIES = "VIXCLS"
AMIHUD_SCALE = 1e6

_COMPANY_COLUMNS: dict[str, pl.DataType] = {
    # The primary class whose prices the row uses.
    "security": pl.String(),
    "log_market_cap": pl.Float64(),
    # The size tercile among the session's Universe companies with a market value, 1 smallest to
    # 3 largest, or 0 when the company's is unknown (as Calibration groups count it).
    "size_group": pl.Int8(),
    # Fama-French 12 industry of the SIC code known then; Unknown when it is learnt only later.
    "sector": pl.String(),
    # Dimson beta against SPY over sessions -250 to -21, as the market model applies it that day.
    "beta": pl.Float64(),
    # Standard deviations of daily returns and of market-model abnormal returns over 60 sessions.
    "total_vol_60": pl.Float64(),
    "idiosyncratic_vol_60": pl.Float64(),
    # The mean absolute market-model abnormal return of a day, recent days weighing more: the unit
    # the Predictive track's models forecast in (spec 11.3).
    "typical_move": pl.Float64(),
    # Amihud (2002) illiquidity: mean absolute return per million dollars traded, over 60 sessions.
    "amihud_60": pl.Float64(),
    "log_dollar_volume_60": pl.Float64(),
}

COMPANY_FEATURES_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "session": pl.Date(),
    "known_at": pl.Datetime("us", "UTC"),
    **_COMPANY_COLUMNS,
}

_REGIME_COLUMNS: dict[str, pl.DataType] = {
    # VIX at the session's close, in index points.
    "vix": pl.Float64(),
    # The standard deviation of SPY's daily returns over 20 sessions.
    "market_vol_20": pl.Float64(),
    # Universe Events with Day 0 in the week of sessions through this one, known by `known_at`.
    "weekly_events": pl.Int32(),
}

REGIME_FEATURES_SCHEMA: dict[str, pl.DataType] = {
    "session": pl.Date(),
    "known_at": pl.Datetime("us", "UTC"),
    **_REGIME_COLUMNS,
}

EVENT_FEATURES_SCHEMA: dict[str, pl.DataType] = {
    "event_id": pl.String(),
    "cik": pl.Int64(),
    "first_accepted_at": pl.Datetime("us", "UTC"),
    # The earlier of the first disclosure's acceptance and the open of its Day 0.
    "cutoff": pl.Datetime("us", "UTC"),
    # The latest Knowledge time among the company and regime rows used, before the cutoff.
    "known_at": pl.Datetime("us", "UTC"),
    # The first disclosure's attributes, known from the Release moment.
    "event_class": pl.String(),
    "material_kinds": pl.List(pl.String()),
    "filing_lag": pl.Int32(),
    # before_open, during_session or after_close of its Eastern date's session, or closed_day.
    "time_of_day": pl.String(),
    # The calendar of the first disclosure's Day 0: ISO weekday, month, and whether the next
    # weekday is a market holiday.
    "weekday": pl.Int8(),
    "month": pl.Int8(),
    "pre_holiday": pl.Boolean(),
    **{name: dtype for name, dtype in _COMPANY_COLUMNS.items() if name != "security"},
    **_REGIME_COLUMNS,
}


def _minimum(window: int) -> int:
    return math.ceil(window * MIN_SHARE)


def _ordinals(sessions: pl.DataFrame) -> pl.DataFrame:
    return (
        sessions.sort("session")
        .with_row_index("ordinal")
        .with_columns(pl.col("ordinal").cast(pl.Int64))
    )


def company_features(
    universe: pl.DataFrame,
    returns: pl.DataFrame,
    abnormal: pl.DataFrame,
    sessions: pl.DataFrame,
) -> pl.DataFrame:
    """Each Universe company's size, risk and liquidity at the close of each session it traded.

    `universe` holds the Universe table's rows (cik, session, security, ret, dollar_volume,
    market_cap, sic, sic_backfilled, in_universe), including sessions a company was outside the
    Universe, since its windows reach over them; `returns` the daily returns' (security, session,
    gap, suspect); `abnormal` the abnormal returns' (security, session, beta, ar_market).
    """
    window, minimum = f"{COMPANY_WINDOW}i", _minimum(COMPANY_WINDOW)

    def rolling_std(values: pl.Expr) -> pl.Expr:
        return values.rolling_std_by("ordinal", window, min_samples=minimum).over("cik")

    def rolling_mean(values: pl.Expr) -> pl.Expr:
        return values.rolling_mean_by("ordinal", window, min_samples=minimum).over("cik")

    one_session = pl.col("ret").is_not_null() & (pl.col("gap") == 0) & ~pl.col("suspect")
    priced = ~pl.col("suspect") & (pl.col("dollar_volume") > 0)
    move = pl.when(one_session).then(pl.col("ar_market").abs())
    typical_move = (
        move.ewm_mean(half_life=TYPICAL_MOVE_HALF_LIFE, adjust=True, ignore_nulls=True)
        .forward_fill()
        .over("cik")
    )
    frame = (
        universe.join(returns, on=["security", "session"], how="left")
        .join(abnormal, on=["security", "session"], how="left")
        .join(_ordinals(sessions).select("session", "ordinal", "close_at"), on="session")
        .sort("cik", "session")
        .with_columns(
            rolling_std(pl.when(one_session).then(pl.col("ret"))).alias("total_vol_60"),
            rolling_std(pl.when(one_session).then(pl.col("ar_market"))).alias(
                "idiosyncratic_vol_60"
            ),
            pl.when(move.is_not_null().cum_sum().over("cik") >= minimum)
            .then(typical_move)
            .alias("typical_move"),
            (
                rolling_mean(
                    pl.when(one_session & priced).then(
                        pl.col("ret").abs() / pl.col("dollar_volume")
                    )
                )
                * AMIHUD_SCALE
            ).alias("amihud_60"),
            rolling_mean(pl.when(priced).then(pl.col("dollar_volume")))
            .log()
            .alias("log_dollar_volume_60"),
        )
        .filter(pl.col("in_universe"))
    )
    return (
        size_groups(frame)
        .with_columns(
            (pl.col("close_at") + AFTER_HOURS).alias("known_at"),
            pl.col("market_cap").log().alias("log_market_cap"),
            pl.when(pl.col("sic_backfilled"))
            .then(pl.lit(UNKNOWN_SECTOR))
            .otherwise(sector_expr("sic"))
            .alias("sector"),
        )
        .select(COMPANY_FEATURES_SCHEMA.keys())
        .cast(pl.Schema(COMPANY_FEATURES_SCHEMA))
        .sort("session", "cik")
    )


def weekly_events(event_filings: pl.DataFrame, regime_sessions: pl.DataFrame) -> pl.DataFrame:
    """The number of Events with Day 0 in each session's week, counting each from when it is known.

    `event_filings` holds (cik, accepted_at, day0) of Universe companies' Event filings;
    `regime_sessions` (session, ordinal, known_at). A Source's filings with one Day 0 are one Event,
    known from the first. It counts at the sessions from its Day 0 through the fourth after, from
    the first whose row is known after its acceptance.
    """
    by_session = regime_sessions.select("session", "ordinal").rename({"session": "day0"})
    known = regime_sessions.select(
        pl.col("known_at").alias("_known_at"), pl.col("ordinal").alias("known_ordinal")
    ).sort("_known_at")
    events = (
        event_filings.group_by("cik", "day0")
        .agg(pl.col("accepted_at").min())
        .join(by_session, on="day0")
        .sort("accepted_at")
        .join_asof(
            known,
            left_on="accepted_at",
            right_on="_known_at",
            strategy="forward",
            allow_exact_matches=False,
        )
        # Accepted after the last session's row: not known yet.
        .drop_nulls("known_ordinal")
        .with_columns(
            pl.max_horizontal("ordinal", "known_ordinal").alias("start"),
            (pl.col("ordinal") + WEEK).alias("stop"),
        )
        .filter(pl.col("start") < pl.col("stop"))
    )
    changes = (
        pl.concat(
            [
                events.group_by(pl.col("start").alias("ordinal")).agg(pl.len().cast(pl.Int64)),
                events.group_by(pl.col("stop").alias("ordinal")).agg(-pl.len().cast(pl.Int64)),
            ]
        )
        .group_by("ordinal")
        .agg(pl.col("len").sum().alias("change"))
    )
    return (
        regime_sessions.select("session", "ordinal")
        .join(changes, on="ordinal", how="left")
        .sort("ordinal")
        .select("session", pl.col("change").fill_null(0).cum_sum().alias("weekly_events"))
    )


def regime_features(
    market: pl.DataFrame,
    vix: pl.DataFrame,
    event_filings: pl.DataFrame,
    universe: pl.DataFrame,
    sessions: pl.DataFrame,
) -> pl.DataFrame:
    """The market's state at the close of each session SPY traded.

    `market` holds SPY's daily returns (session, ret, gap, suspect); `vix` VIX's closes (date,
    value); `event_filings` (cik, accepted_at, day0) of filings that are Events without
    classification; `universe` (cik, session, in_universe).
    """
    one_session = pl.col("ret").is_not_null() & (pl.col("gap") == 0) & ~pl.col("suspect")
    grid = (
        _ordinals(sessions)
        .join(market, on="session")
        .sort("ordinal")
        .with_columns(
            pl.when(one_session)
            .then(pl.col("ret"))
            .rolling_std_by("ordinal", f"{MARKET_WINDOW}i", min_samples=_minimum(MARKET_WINDOW))
            .alias("market_vol_20"),
            (pl.col("close_at") + VIX_CLOSE).alias("known_at"),
        )
        .join(
            vix.select(pl.col("date").alias("session"), pl.col("value").alias("vix")),
            on="session",
            how="left",
        )
    )
    in_universe = universe.filter(pl.col("in_universe")).select(
        "cik", pl.col("session").alias("day0")
    )
    counts = weekly_events(
        event_filings.join(in_universe, on=["cik", "day0"]),
        grid.select("session", "ordinal", "known_at"),
    )
    return (
        grid.join(counts, on="session")
        .select(REGIME_FEATURES_SCHEMA.keys())
        .cast(pl.Schema(REGIME_FEATURES_SCHEMA))
        .sort("session")
    )


def _time_of_day() -> pl.Expr:
    """The part of its Eastern date's session in which `first_accepted_at` falls."""
    accepted = pl.col("first_accepted_at")
    return (
        pl.when(pl.col("_open_at").is_null())
        .then(pl.lit("closed_day"))
        .when(accepted < pl.col("_open_at"))
        .then(pl.lit("before_open"))
        .when(accepted < pl.col("_close_at"))
        .then(pl.lit("during_session"))
        .otherwise(pl.lit("after_close"))
    )


def latest_known(
    frame: pl.DataFrame, features: pl.DataFrame, moment: str, by: list[str], suffix: str
) -> pl.DataFrame:
    """Join each row to the latest feature row known strictly before its moment.

    The feature row's Knowledge time comes along as `known_at_<suffix>`.
    """
    known = f"known_at_{suffix}"
    return frame.sort(moment).join_asof(
        features.rename({"known_at": known}).sort(known),
        left_on=moment,
        right_on=known,
        by=by or None,
        strategy="backward",
        allow_exact_matches=False,
        check_sortedness=False,
    )


def event_features(
    events: pl.DataFrame,
    disclosures: pl.DataFrame,
    company: pl.DataFrame,
    regime: pl.DataFrame,
    sessions: pl.DataFrame,
) -> pl.DataFrame:
    """Each Event as its first disclosure showed it, with the Source's and the market's state.

    `events` holds the Events (event_id, cik, first_accepted_at); `disclosures` the timed
    disclosures that are Events on their own, among them each Event's first, whose accession is the
    Event's id; `company` and `regime` the feature tables.
    """
    hours = sessions.select(
        "session", pl.col("open_at").alias("_open_at"), pl.col("close_at").alias("_close_at")
    )
    first = (
        events.select("event_id", "cik", "first_accepted_at")
        .join(
            disclosures.select(
                "cik",
                pl.col("accession").alias("event_id"),
                "event_class",
                "material_kinds",
                "filing_lag",
                "day0",
            ),
            on=["cik", "event_id"],
        )
        .join(
            hours.select(pl.col("session").alias("day0"), pl.col("_open_at").alias("_day0_open")),
            on="day0",
        )
        .with_columns(
            pl.min_horizontal("first_accepted_at", "_day0_open").alias("cutoff"),
            pl.col("first_accepted_at").dt.convert_time_zone(EASTERN).dt.date().alias("session"),
            pl.col("day0").dt.weekday().alias("weekday"),
            pl.col("day0").dt.month().alias("month"),
            ~pl.col("day0")
            .dt.add_business_days(1)
            .is_in(sessions.get_column("session").implode())
            .alias("pre_holiday"),
        )
        .join(hours, on="session", how="left")
        .with_columns(_time_of_day().alias("time_of_day"))
    )
    with_company = latest_known(
        first, company.drop("session", "security"), "cutoff", ["cik"], "company"
    )
    with_regime = latest_known(with_company, regime.drop("session"), "cutoff", [], "regime")
    return (
        with_regime.with_columns(
            pl.max_horizontal("known_at_company", "known_at_regime").alias("known_at")
        )
        .select(EVENT_FEATURES_SCHEMA.keys())
        .cast(pl.Schema(EVENT_FEATURES_SCHEMA))
        .sort("first_accepted_at", "event_id")
    )


def _years(_: Context) -> list[str]:
    return [str(year) for year in range(FIRST_BAR_DATE.year, datetime.now(UTC).year + 1)]


def _year_rows(year: str, columns: list[str]) -> Rows:
    """The rows of a session-keyed table that a year's company features read."""
    first = date(int(year), 1, 1)
    return Rows.of(
        known="session", since=first - LOOKBACK, at=date(int(year), 12, 31), columns=columns
    )


_UNIVERSE_COLUMNS = [
    "cik",
    "security",
    "ret",
    "dollar_volume",
    "market_cap",
    "sic",
    "sic_backfilled",
    "in_universe",
]
_RETURN_COLUMNS = ["security", "gap", "suspect"]
_ABNORMAL_COLUMNS = ["security", "beta", "ar_market"]


def _company_reads(_: Context, year: str) -> dict[str, Read]:
    return {
        "universe": _year_rows(year, _UNIVERSE_COLUMNS),
        "daily_returns": _year_rows(year, _RETURN_COLUMNS),
        "abnormal_returns": _year_rows(year, _ABNORMAL_COLUMNS),
    }


def _company_features(context: Context, year: str) -> pl.DataFrame:
    tables = context.tables
    features = company_features(
        tables.select("universe", _year_rows(year, _UNIVERSE_COLUMNS)),
        tables.select("daily_returns", _year_rows(year, _RETURN_COLUMNS)),
        tables.select("abnormal_returns", _year_rows(year, _ABNORMAL_COLUMNS)),
        tables.read("sessions"),
    )
    return features.filter(pl.col("session").dt.year() == int(year))


def _market_securities(context: Context) -> list[str]:
    securities = context.tables.read("securities").filter(pl.col("is_market"))
    return sorted(securities.get_column("security").unique().to_list())


def _market_rows(context: Context) -> Rows:
    return Rows.of(
        where={"security": _market_securities(context)},
        columns=["session", "ret", "gap", "suspect"],
    )


def _regime_reads(context: Context, _: str) -> dict[str, Read]:
    return {
        "fred_series": [latest_partition(context, "fred_series")],
        "daily_returns": _market_rows(context),
    }


def _regime_features(context: Context, _: str) -> pl.DataFrame:
    tables = context.tables
    fred = tables.read("fred_series", [latest_partition(context, "fred_series")])
    event_filings = (
        pl.scan_parquet(tables.glob("event_filings"))
        .filter(~pl.col("needs_classification"))
        .select("cik", "accepted_at", "day0")
        .collect()
    )
    universe = (
        pl.scan_parquet(tables.glob("universe")).select("cik", "session", "in_universe").collect()
    )
    return regime_features(
        tables.select("daily_returns", _market_rows(context)).drop("security"),
        fred.filter(pl.col("series") == VIX_SERIES),
        event_filings,
        universe,
        tables.read("sessions"),
    )


def _event_features(context: Context, corpus: str) -> pl.DataFrame:
    tables = context.tables
    events = tables.read("events", [corpus])
    ciks = events.get_column("cik").unique().implode()
    company = (
        pl.scan_parquet(tables.glob("company_features")).filter(pl.col("cik").is_in(ciks)).collect()
    )
    return event_features(
        events,
        corpus_event_disclosures(context, corpus),
        company,
        tables.read("regime_features"),
        tables.read("sessions"),
    )


def _event_reads(context: Context, corpus: str) -> dict[str, Read]:
    return {**event_disclosure_reads(context, corpus), "events": [corpus]}


COMPANY_FEATURES = Step(
    name="company_features",
    version="2",
    compute=_company_features,
    partitions=_years,
    inputs=("universe", "daily_returns", "abnormal_returns", "sessions"),
    reads=_company_reads,
    checks=(
        checks.schema(COMPANY_FEATURES_SCHEMA),
        checks.not_null("cik", "session", "known_at", "security", "size_group", "sector"),
        checks.unique("cik", "session"),
        checks.in_range("total_vol_60", 0.0),
        checks.in_range("idiosyncratic_vol_60", 0.0),
        checks.in_range("typical_move", 0.0),
        checks.in_range("amihud_60", 0.0),
    ),
)

REGIME_FEATURES = Step(
    name="regime_features",
    version="1",
    compute=_regime_features,
    partitions=lambda _: ["all"],
    inputs=("daily_returns", "securities", "fred_series", "event_filings", "universe", "sessions"),
    reads=_regime_reads,
    checks=(
        checks.schema(REGIME_FEATURES_SCHEMA),
        checks.not_null("session", "known_at", "weekly_events"),
        checks.unique("session"),
        checks.in_range("vix", 0.0),
        checks.in_range("market_vol_20", 0.0),
        checks.in_range("weekly_events", 0),
    ),
)

EVENT_FEATURES = Step(
    name="event_features",
    version="2",
    compute=_event_features,
    partitions=lambda context: [context.settings.corpus],
    inputs=(*EVENT_DISCLOSURE_INPUTS, "events", "company_features", "regime_features"),
    reads=_event_reads,
    checks=(
        checks.schema(EVENT_FEATURES_SCHEMA),
        checks.not_null(
            "event_id",
            "cik",
            "cutoff",
            "event_class",
            "filing_lag",
            "time_of_day",
            "weekday",
            "month",
            "pre_holiday",
        ),
        checks.unique("event_id"),
        checks.knowledge_before("known_at", "cutoff"),
    ),
)

STEPS = (COMPANY_FEATURES, REGIME_FEATURES, EVENT_FEATURES)
