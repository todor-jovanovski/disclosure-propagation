"""Total daily returns of each security from raw closes and its own corporate actions (spec 4.3).

The return from the previous traded session's close adds back what each share received in between:

    ret = (close * split_factor + dividend + spin_off_value) / previous_close - 1

Corporate actions are matched to the security that held their symbol on their date, as resolved by
the `securities` step, not to whatever traded under the symbol, which is what Alpaca's own adjusted
bars get wrong. Splits, stock dividends and exchanges of shares change the share count only on a
session whose price confirms them, and restated XBRL facts supply the splits Alpaca never lists
(the splits module). Bars without volume carry no trade and are skipped, so a return can span
several sessions (`gap` counts the skipped ones). A spin-off whose new shares have no price leaves
that session's return unknown rather than wrong. A return that is likely wrong, a bad print or a
change of shares no record dates, is marked `suspect` and left out downstream.
"""

import math

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step
from disprop.splits import (
    SHARE_KINDS,
    moves,
    recorded_changes,
    restated_changes,
    restated_ratios,
)
from disprop.steps.securities import with_ordinals
from disprop.steps.universe import EXCLUDED_SIC

CASH_DIVIDEND = "cash_dividend"
SPIN_OFF = "spin_off"
BLANK_CHECK_SICS = [code for code, kind in EXCLUDED_SIC.items() if kind == "blank_check"]
# Days after its date within which a security that held a record's symbol at another time must
# trade for the record to be its own.
FALLBACK_DAYS = 7
# A one-session move this large that the next session undoes to within REVERSAL is a bad print,
# as is one that the next session reverses by as much on less than THIN of the usual volume.
SPIKE = 0.5
REVERSAL = 0.1
THIN = 0.1
# A price that at least doubles while the shares traded, on the day and after, shrink by about as
# much: the share basis changed without a record (BASIS_TOLERANCE of the move's own log size), and
# the day had less than BASIS_VOLUME times the usual volume, where news would multiply it.
BASIS_MOVE = 2.0
BASIS_TOLERANCE = 0.5
BASIS_VOLUME = 2.0
# Sessions over which the usual volume is the median, before a session and after the next one.
VOLUME_SESSIONS = 20

DAILY_RETURNS_SCHEMA: dict[str, pl.DataType] = {
    "security": pl.String(),
    "session": pl.Date(),
    "symbol": pl.String(),
    "close": pl.Float64(),
    "volume": pl.Int64(),
    "gap": pl.Int32(),
    "split_factor": pl.Float64(),
    "dividend": pl.Float64(),
    "spin_off_value": pl.Float64(),
    "ret": pl.Float64(),
    "suspect": pl.Boolean(),
}


def assign_actions(
    actions: pl.DataFrame, intervals: pl.DataFrame, traded: pl.DataFrame
) -> pl.DataFrame:
    """Match actions to the security holding their symbol, at its first trade on or after them.

    An action dated on the day its security changes symbol is listed under the old one (Cryptyde's
    1-for-50 reverse split as TYDE on the day it began trading as OCTO), so it belongs to the
    security that held the symbol until then, unless another holds the symbol that day.
    """
    held = pl.col("valid_to").is_null() | (pl.col("effective_date") < pl.col("valid_to"))
    candidates = actions.join(
        intervals.select("security", "symbol", "valid_from", "valid_to"), on="symbol"
    ).filter(
        pl.col("effective_date") >= pl.col("valid_from"),
        held | (pl.col("effective_date") == pl.col("valid_to")),
    )
    holding = candidates.filter(held)
    renamed = candidates.filter(~held).join(holding.select("id"), on="id", how="anti")
    matched = pl.concat([holding, renamed]).drop("valid_from", "valid_to")
    sessions = traded.select("security", pl.col("session").alias("effective_date"), "session")
    return (
        matched.sort("effective_date")
        .join_asof(
            sessions.sort("effective_date"),
            on="effective_date",
            by="security",
            strategy="forward",
            check_sortedness=False,
        )
        .filter(pl.col("session").is_not_null())
    )


def share_candidates(
    records: pl.DataFrame, intervals: pl.DataFrame, traded: pl.DataFrame
) -> pl.DataFrame:
    """The securities a record that changes the share count may belong to, by priority.

    0 for the symbol's holder on the record's date, 1 for the security that held it until that
    day (a split listed under the old symbol on the day of a new one), 2 for a security that held
    it at another time (Alpaca lists Bonanza Creek's 2017 exchange of shares under CIVI, its symbol
    from 2021), with the first session each traded on or after the date.
    """
    candidates = (
        records.select("id", "symbol", "effective_date")
        .join(intervals.select("security", "symbol", "valid_from", "valid_to"), on="symbol")
        .with_columns(
            pl.when(
                (pl.col("effective_date") >= pl.col("valid_from"))
                & (pl.col("valid_to").is_null() | (pl.col("effective_date") < pl.col("valid_to")))
            )
            .then(0)
            .when(pl.col("effective_date") == pl.col("valid_to"))
            .then(1)
            .otherwise(2)
            .alias("priority")
        )
        .sort("priority")
        .unique(["id", "security"], keep="first")
    )
    sessions = traded.select("security", pl.col("session").alias("effective_date"), "session")
    return (
        candidates.sort("effective_date")
        .join_asof(
            sessions.sort("effective_date"),
            on="effective_date",
            by="security",
            strategy="forward",
            check_sortedness=False,
        )
        .filter(
            pl.col("session").is_not_null(),
            (pl.col("priority") < 2)
            | ((pl.col("session") - pl.col("effective_date")).dt.total_days() <= FALLBACK_DAYS),
        )
        .select("id", "security", "session", "priority")
    )


def spin_off_values(
    spin_offs: pl.DataFrame, intervals: pl.DataFrame, traded: pl.DataFrame
) -> pl.DataFrame:
    """The value per source share of each spin-off: new shares per share times their first close."""
    new_security = (
        spin_offs.join(
            intervals.select(
                pl.col("security").alias("new_security"),
                pl.col("symbol").alias("new_symbol"),
                "valid_from",
                "valid_to",
            ),
            on="new_symbol",
        )
        .filter(
            pl.col("effective_date") >= pl.col("valid_from"),
            pl.col("valid_to").is_null() | (pl.col("effective_date") < pl.col("valid_to")),
        )
        .select("id", "new_security")
    )
    first_close = traded.select(
        pl.col("security").alias("new_security"),
        pl.col("session").alias("effective_date"),
        pl.col("close").alias("new_close"),
    ).sort("effective_date")
    priced = (
        spin_offs.join(new_security, on="id", how="left")
        # A spin-off into the security itself records the new CUSIP of a split.
        .filter(pl.col("new_security").is_null() | (pl.col("new_security") != pl.col("security")))
        .sort("effective_date")
        .join_asof(
            first_close,
            on="effective_date",
            by="new_security",
            strategy="forward",
            check_sortedness=False,
        )
    )
    return priced.select(
        "security",
        "session",
        (pl.col("new_rate") / pl.col("old_rate") * pl.col("new_close")).alias("value"),
    )


def share_changes(
    traded: pl.DataFrame,
    intervals: pl.DataFrame,
    records: pl.DataFrame,
    restated: pl.DataFrame,
    owned: pl.DataFrame,
    blank_checks: pl.DataFrame,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Each security's split factor by session, and the sessions of spin-offs recorded as splits.

    `traded` holds (security, session, session_ordinal, open, close, distribution), `records`
    Alpaca's split, stock dividend and stock merger records, `restated` the splits restated XBRL
    facts imply (cik, concept, factor, after, before), `owned` each company's securities (cik,
    security), and `blank_checks` the companies that ever were one (cik).
    """
    session_moves = moves(traded)
    recorded, spin_offs = recorded_changes(
        records, share_candidates(records, intervals, traded), session_moves
    )
    per_session = recorded.group_by("security", "session").agg(
        pl.col("factor").product().alias("recorded")
    )
    residual = session_moves.join(per_session, on=["security", "session"], how="left").with_columns(
        (pl.col(move) + pl.col("recorded").fill_null(1.0).log()).alias(move)
        for move in ("lq", "lg")
    )
    restated_splits = restated_changes(restated, owned, residual, recorded, blank_checks)
    factors = (
        pl.concat([recorded, restated_splits])
        .group_by("security", "session")
        .agg(pl.col("factor").product().alias("split_factor"))
    )
    return factors, spin_offs


def _spin_off_sums(spin_offs: pl.DataFrame) -> pl.DataFrame:
    """The spin-off value per share of each security's session; a sum over any unknown value stays
    unknown."""
    return spin_offs.group_by("security", "session").agg(
        pl.when(pl.col("value").null_count() == 0)
        .then(pl.col("value").sum())
        .alias("spin_off_value"),
        pl.lit(True).alias("has_spin_off"),
    )


def daily_returns(
    traded: pl.DataFrame,
    intervals: pl.DataFrame,
    actions: pl.DataFrame,
    sessions: pl.DataFrame,
    restated: pl.DataFrame,
    owned: pl.DataFrame,
    blank_checks: pl.DataFrame,
) -> pl.DataFrame:
    """Returns of every security from its traded bars (security, session, open, close, volume).

    `restated`, `owned` and `blank_checks` serve the splits that restated XBRL facts imply
    (`share_changes`).
    """
    traded = with_ordinals(traded, sessions, "session").sort("security", "session")
    assigned = assign_actions(
        actions.filter(pl.col("kind").is_in([CASH_DIVIDEND, SPIN_OFF])), intervals, traded
    )
    dividends = (
        assigned.filter(pl.col("kind") == CASH_DIVIDEND)
        .group_by("security", "session")
        .agg(pl.col("rate").sum().alias("dividend"))
    )
    spin_offs = spin_off_values(assigned.filter(pl.col("kind") == SPIN_OFF), intervals, traded)
    distributions = (
        traded.join(dividends, on=["security", "session"], how="left")
        .join(_spin_off_sums(spin_offs), on=["security", "session"], how="left")
        .with_columns(
            (
                pl.col("dividend").fill_null(0.0)
                + pl.when(pl.col("has_spin_off").is_null()).then(0.0).otherwise("spin_off_value")
            ).alias("distribution")
        )
    )
    factors, recorded_spin_offs = share_changes(
        distributions,
        intervals,
        actions.filter(pl.col("kind").is_in(SHARE_KINDS)),
        restated,
        owned,
        blank_checks,
    )
    spin_offs = _spin_off_sums(
        pl.concat(
            [spin_offs, recorded_spin_offs.with_columns(pl.lit(None, pl.Float64).alias("value"))]
        )
    )
    symbols = intervals.select("security", pl.col("valid_from").alias("session"), "symbol").sort(
        "session"
    )
    return (
        traded.join(factors, on=["security", "session"], how="left")
        .join(dividends, on=["security", "session"], how="left")
        .join(spin_offs, on=["security", "session"], how="left")
        .sort("session")
        .join_asof(symbols, on="session", by="security", check_sortedness=False)
        .sort("security", "session")
        .with_columns(
            (pl.col("session_ordinal").diff().over("security") - 1).cast(pl.Int32).alias("gap"),
            pl.col("split_factor").fill_null(1.0),
            pl.col("dividend").fill_null(0.0),
            pl.when(pl.col("has_spin_off").is_null())
            .then(0.0)
            .otherwise(pl.col("spin_off_value"))
            .alias("spin_off_value"),
            pl.col("close").shift(1).over("security").alias("previous_close"),
        )
        .with_columns(
            (
                (
                    pl.col("close") * pl.col("split_factor")
                    + pl.col("dividend")
                    + pl.col("spin_off_value")
                )
                / pl.col("previous_close")
                - 1
            ).alias("ret")
        )
        .with_columns(suspect_returns())
        .select(DAILY_RETURNS_SCHEMA.keys())
        .cast(pl.Schema(DAILY_RETURNS_SCHEMA))
    )


def suspect_returns() -> pl.Expr:
    """Whether each session's return is likely wrong, over a frame sorted by security and session.

    A bad print shows as a move of more than SPIKE that the next session undoes (to within
    REVERSAL, or on thin volume as far as it went: $0.0001 between closes of $0.33 and $0.23),
    and both sessions are marked. A move that multiplies the price by BASIS_MOVE or more while
    the shares traded fall by about the same factor and the day brings no burst of volume is a
    reverse split or an exchange of shares that no record dates, such as new shares issued out of
    bankruptcy under the old ticker (Seadrill on 3 July 2018, Whiting on 2 September 2020).
    """
    ret, next_ret = pl.col("ret"), pl.col("ret").shift(-1).over("security")
    volume = pl.col("volume").cast(pl.Float64)
    usual_before = volume.shift(1).rolling_median(VOLUME_SESSIONS, min_samples=VOLUME_SESSIONS // 2)
    usual_after = volume.shift(-VOLUME_SESSIONS - 1).rolling_median(
        VOLUME_SESSIONS, min_samples=VOLUME_SESSIONS // 2
    )
    before, after = usual_before.over("security"), usual_after.over("security")
    reversed_move = ((1 + ret) * (1 + next_ret) - 1).abs() < REVERSAL
    thin_reversal = (next_ret.abs() > SPIKE) & (ret * next_ret < 0) & (volume < THIN * before)
    spike = ((ret.abs() > SPIKE) & (reversed_move | thin_reversal)).fill_null(False)
    move = (1 + ret).log()
    basis = (
        (move >= math.log(BASIS_MOVE))
        & ((move + (after / before).log()).abs() < BASIS_TOLERANCE * move)
        & (volume < BASIS_VOLUME * before)
    ).fill_null(False)
    return (spike | spike.shift(1).over("security").fill_null(False) | basis).alias("suspect")


def _daily_returns(context: Context, _: str) -> pl.DataFrame:
    securities = context.tables.read("securities")
    sessions = context.tables.read("sessions")
    representatives = securities.select(
        "security", "query_symbol", "query_asof", "first_session", "last_session"
    ).unique()
    traded = (
        pl.scan_parquet(context.tables.glob("daily_bars"))
        .join(
            representatives.lazy(),
            left_on=["symbol", "asof"],
            right_on=["query_symbol", "query_asof"],
        )
        .filter(
            pl.col("session").is_between(pl.col("first_session"), pl.col("last_session")),
            pl.col("volume") > 0,
        )
        .select("security", "session", "open", "close", "volume")
        .collect()
    )
    off_calendar = traded.join(sessions.select("session"), on="session", how="anti")
    if off_calendar.height:
        raise RuntimeError(f"{off_calendar.height} bars fall outside NYSE sessions")
    actions = context.tables.read("corporate_actions").filter(
        pl.col("kind").is_in([*SHARE_KINDS, CASH_DIVIDEND, SPIN_OFF])
    )
    intervals = securities.select("security", "symbol", "valid_from", "valid_to")
    facts = pl.scan_parquet(context.tables.glob("xbrl_facts")).select(
        "cik", "concept", "unit", "period_start", "period_end", "value", "accession", "filed"
    )
    equity = securities.filter(pl.col("kind") == "equity").select("security").unique()
    owned = (
        context.tables.read("security_owners")
        .filter(pl.col("status") == "matched")
        .select("cik", "security")
        .unique()
        .join(equity, on="security")
    )
    blank_checks = (
        context.tables.read("sic_history")
        .filter(pl.col("sic").is_in(BLANK_CHECK_SICS))
        .select("cik")
        .unique()
    )
    return daily_returns(
        traded, intervals, actions, sessions, restated_ratios(facts.collect()), owned, blank_checks
    ).sort("security", "session")


DAILY_RETURNS = Step(
    name="daily_returns",
    version="4",
    compute=_daily_returns,
    partitions=lambda _: ["all"],
    inputs=(
        "daily_bars",
        "securities",
        "security_owners",
        "corporate_actions",
        "xbrl_facts",
        "sic_history",
        "sessions",
    ),
    checks=(
        checks.schema(DAILY_RETURNS_SCHEMA),
        checks.not_null("security", "session", "symbol", "close", "volume"),
        checks.unique("security", "session"),
        checks.in_range("close", 0.0),
    ),
)

STEPS = (DAILY_RETURNS,)
