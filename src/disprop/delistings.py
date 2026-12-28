"""When companies were delisted, and what the shares of those that failed returned (spec 3.2).

A delisting notice (Form 25) covers one class of securities. A company that stays listed files one
for a matured note, an expired warrant or a move to another exchange, so notices alone would strike
Micron, JPMorgan and some two hundred others off. Nor does a deregistration (Form 15) tell them
apart: a listed company deregisters single classes too, and one that is bankrupt or bought, with
bonds in public hands, goes on reporting without one (SVB Financial, Baker Hughes). What tells is
the trading: a company is delisted when its shares have not traded for five sessions and a notice
came from thirty days before the last one on, or without a notice when they have not for sixty.
That is known at a moment once both are in, and holds until the shares trade again. For a company
whose trades the store does not hold, a notice and a deregistration within four months stand for it.

A stock's trades end at its last session on an exchange. For an acquired firm that is no loss of
information, since its last close already sits at the deal's terms. For a firm delisted for its
performance, trading goes on over the counter at much lower prices that no free source carries, so
leaving the last session's return as the final one would make failures look better than they were
(Shumway 1997). Such a delisting takes a replacement return on the session after its last one: the
mean return of performance delistings on its exchange, -30% on NYSE and NYSE American (Shumway
1997) and -55% on Nasdaq (Shumway and Warther 1999).

A delisting counts as one for performance when a delisting notice came with the stock's last
session, no record says it was merged or redeemed, and either the company reported a bankruptcy
(8-K Item 1.03) in the year before or the stock's last closes were below $1, the exchanges' minimum
bid. The exchange is the one that filed the notice, whose CIK starts the notice's accession number;
a notice the company filed itself takes the exchange of its latest listing, and NYSE's milder
return where neither says.
"""

from datetime import timedelta

import polars as pl

DELISTING_FORMS = ("25", "25-NSE")
DEREGISTRATION_FORMS = ("15-12B", "15-12G", "15-15D")
# How long before and after its notice a class is deregistered, and by when its trades have ended.
DEREGISTRATION_WINDOW = (timedelta(days=-30), timedelta(days=120))
# Sessions without a trade after which a company's shares have stopped trading, with a delisting
# notice and without one, and how long before their last session the notice can come.
SILENT_SESSIONS = 5
LONG_SILENCE = 60
NOTICE_LEAD = timedelta(days=30)

DELISTINGS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    # Null for one that no notice came with.
    "notice": pl.Datetime("us", "UTC"),
    # Whether a deregistration came with the notice.
    "deregistered": pl.Boolean(),
    # Null for a company whose trades the store does not hold.
    "last_session": pl.Date(),
    # The close of the last session, or the notice without one.
    "ended_at": pl.Datetime("us", "UTC"),
    # When it was known, and when the shares traded again, if they did.
    "delisted_from": pl.Datetime("us", "UTC"),
    "delisted_to": pl.Datetime("us", "UTC"),
}

REPLACEMENT = {"NYSE": -0.30, "Nasdaq": -0.55}
# The CIK under which Nasdaq files its delisting notices.
NASDAQ_FILER = "0001354457"
EXCHANGE_NOTICE = "25-NSE"
MERGER_KINDS = (
    "cash_merger",
    "stock_merger",
    "stock_and_cash_merger",
    "redemption",
    "reorganization",
)
BANKRUPTCY_ITEM = "1.03"
MINIMUM_BID = 1.0
# The sessions whose median close is compared with the minimum bid.
LAST_SESSIONS = 20
# How far a notice, a merger's record and a bankruptcy may lie from the last session, in days.
NOTICE_DAYS = (-30, 90)
MERGER_DAYS = (-10, 30)
BANKRUPTCY_DAYS = (-365, 30)

FINAL_RETURNS_SCHEMA: dict[str, pl.DataType] = {
    "security": pl.String(),
    "cik": pl.Int64(),
    "last_session": pl.Date(),
    # bankruptcy or minimum_bid.
    "reason": pl.String(),
    # NYSE, which stands for NYSE American too, or Nasdaq.
    "exchange": pl.String(),
    "final_return": pl.Float64(),
}


def confirmed_notices(filings: pl.DataFrame) -> pl.DataFrame:
    """Each notice that a deregistration came with, and when both were filed (`cik`, `notice`,
    `confirmed_at`)."""
    before, after = DEREGISTRATION_WINDOW
    notices = filings.filter(pl.col("form").is_in(DELISTING_FORMS)).select(
        "cik", pl.col("accepted_at").alias("notice")
    )
    deregistrations = filings.filter(pl.col("form").is_in(DEREGISTRATION_FORMS)).select(
        "cik", pl.col("accepted_at").alias("deregistered")
    )
    return (
        notices.join(deregistrations, on="cik")
        .filter(
            pl.col("deregistered").is_between(pl.col("notice") + before, pl.col("notice") + after)
        )
        .group_by("cik", "notice")
        .agg(pl.max_horizontal("notice", "deregistered").min().alias("confirmed_at"))
    )


def _silences(traded: pl.DataFrame, sessions: pl.DataFrame) -> pl.DataFrame:
    """The stretches in which each company's shares did not trade: their last session before it,
    its close, when SILENT_SESSIONS and when LONG_SILENCE had passed (null while they have not),
    and the close of the session that ended it (null while it lasts). `sessions` ends with the
    store's trades."""
    calendar = sessions.sort("session").select(
        pl.int_range(pl.len()).alias("number"), "session", "close_at"
    )
    passed = [
        calendar.select(pl.col("number") - count, pl.col("close_at").alias(name))
        for count, name in ((SILENT_SESSIONS, "silent_at"), (LONG_SILENCE, "long_silent_at"))
    ]
    return (
        traded.join(calendar, on="session")
        .sort("cik", "number")
        .with_columns(
            pl.col("number").shift(-1).over("cik").alias("next_number"),
            pl.col("close_at").shift(-1).over("cik").alias("resumed_at"),
        )
        .filter(
            (pl.col("next_number") - pl.col("number")).fill_null(SILENT_SESSIONS + 1)
            > SILENT_SESSIONS
        )
        # A silence the store's sessions do not cover yet finds no session here.
        .join(passed[0], on="number")
        .join(passed[1], on="number", how="left")
        .select(
            "cik",
            pl.col("session").alias("last_session"),
            "close_at",
            "silent_at",
            "long_silent_at",
            "resumed_at",
        )
    )


def delistings(filings: pl.DataFrame, traded: pl.DataFrame, sessions: pl.DataFrame) -> pl.DataFrame:
    """Every company's delistings, each from when it was known until the shares traded again.

    `filings` holds each company's `form` and `accepted_at`, `traded` the sessions its shares
    traded (`cik`, `session`) and `sessions` the calendar (`session`, `close_at`). Cut to what was
    known at a moment, the three give the same delistings for every moment up to it.
    """
    held = sessions.filter(pl.col("session") <= traded.get_column("session").max())
    trades = traded.select("cik", "session").unique()
    notices = filings.filter(pl.col("form").is_in(DELISTING_FORMS)).select(
        "cik", pl.col("accepted_at").alias("notice")
    )
    confirmed = confirmed_notices(filings)
    deregistered = confirmed.select("cik", "notice", pl.lit(True).alias("deregistered"))
    fallen_silent = (
        _silences(trades, held)
        .with_columns((pl.col("close_at") - NOTICE_LEAD).alias("_from"))
        .sort("_from")
        .join_asof(
            notices.sort("notice"),
            left_on="_from",
            right_on="notice",
            by="cik",
            strategy="forward",
            check_sortedness=False,
        )
        # A notice that came after the shares traded again is not of this silence.
        .with_columns(
            pl.when(pl.col("resumed_at").is_null() | (pl.col("notice") < pl.col("resumed_at")))
            .then("notice")
            .alias("notice")
        )
        .with_columns(
            pl.min_horizontal(
                pl.when(pl.col("notice").is_not_null()).then(
                    pl.max_horizontal("notice", "silent_at")
                ),
                "long_silent_at",
            ).alias("delisted_from")
        )
        .join(deregistered, on=["cik", "notice"], how="left")
        .with_columns(pl.col("close_at").alias("ended_at"))
    )
    # Before a company's first trade in the store, or without any, its filings alone tell.
    first_trades = trades.group_by("cik").agg(pl.col("session").min()).join(held, on="session")
    unseen = (
        confirmed.join(
            first_trades.select("cik", pl.col("close_at").alias("resumed_at")),
            on="cik",
            how="left",
        )
        .sort("confirmed_at", "notice")
        .unique("cik", keep="first", maintain_order=True)
        .select(
            "cik",
            "notice",
            pl.lit(True).alias("deregistered"),
            pl.lit(None, pl.Date).alias("last_session"),
            pl.col("notice").alias("ended_at"),
            pl.col("confirmed_at").alias("delisted_from"),
            "resumed_at",
        )
    )
    return (
        pl.concat([fallen_silent.select(unseen.columns), unseen])
        .filter(
            pl.col("delisted_from").is_not_null(),
            pl.col("resumed_at").is_null() | (pl.col("resumed_at") > pl.col("delisted_from")),
        )
        .with_columns(
            pl.col("resumed_at").alias("delisted_to"), pl.col("deregistered").fill_null(False)
        )
        .select(DELISTINGS_SCHEMA.keys())
        .cast(pl.Schema(DELISTINGS_SCHEMA))
        .sort("cik", "delisted_from")
    )


def _near(
    ended: pl.DataFrame, records: pl.DataFrame, on: str, window: tuple[int, int]
) -> pl.Series:
    """The securities with a record (`on`, `day`) within `window` days of their last session."""
    days = (pl.col("day") - pl.col("last_session")).dt.total_days()
    found = ended.join(records, on=on).filter(days.is_between(*window))
    return found.get_column("security").unique()


def final_returns(
    closes: pl.DataFrame,
    owners: pl.DataFrame,
    symbols: pl.DataFrame,
    filings: pl.DataFrame,
    actions: pl.DataFrame,
    listings: pl.DataFrame,
) -> pl.DataFrame:
    """The replacement return of every performance delisting.

    `closes` holds every equity security's `session` and `close`, `owners` its company (`cik`),
    `symbols` the symbols it traded under, `filings` each company's `form`, `accession`,
    `accepted_at` and `items`, `actions` the corporate actions and `listings` each company's
    exchanges.
    """
    data_end = closes.get_column("session").max()
    ended = (
        closes.sort("security", "session")
        .group_by("security")
        .agg(
            pl.col("session").last().alias("last_session"),
            pl.col("close").tail(LAST_SESSIONS).median().alias("last_closes"),
        )
        .filter(pl.col("last_session") < data_end)
        .join(owners, on="security")
    )
    dated = filings.with_columns(pl.col("accepted_at").dt.date().alias("day"))
    noticed = _near(ended, dated.filter(pl.col("form").is_in(DELISTING_FORMS)), "cik", NOTICE_DAYS)
    bankrupt = _near(
        ended,
        dated.filter(pl.col("items").list.contains(BANKRUPTCY_ITEM)),
        "cik",
        BANKRUPTCY_DAYS,
    )
    mergers = actions.filter(pl.col("kind").is_in(MERGER_KINDS)).select(
        "symbol", pl.col("effective_date").alias("day")
    )
    merged = _near(ended.join(symbols, on="security"), mergers, "symbol", MERGER_DAYS)
    listed = (
        listings.filter(pl.col("exchange").is_not_null())
        .sort("last_seen")
        .group_by("cik")
        .agg((pl.col("exchange").last().str.to_lowercase() == "nasdaq").alias("listed_nasdaq"))
    )
    notified = (
        ended.join(dated.filter(pl.col("form") == EXCHANGE_NOTICE), on="cik")
        .filter((pl.col("day") - pl.col("last_session")).dt.total_days().is_between(*NOTICE_DAYS))
        .group_by("security")
        .agg(
            pl.col("accession").str.starts_with(NASDAQ_FILER).any().alias("notified_nasdaq"),
        )
    )
    failed = pl.col("security").is_in(bankrupt.implode())
    return (
        ended.filter(
            pl.col("security").is_in(noticed.implode()),
            ~pl.col("security").is_in(merged.implode()),
            failed | (pl.col("last_closes") < MINIMUM_BID),
        )
        .join(listed, on="cik", how="left")
        .join(notified, on="security", how="left")
        .with_columns(
            pl.when(failed)
            .then(pl.lit("bankruptcy"))
            .otherwise(pl.lit("minimum_bid"))
            .alias("reason"),
            pl.when(pl.coalesce("notified_nasdaq", "listed_nasdaq"))
            .then(pl.lit("Nasdaq"))
            .otherwise(pl.lit("NYSE"))
            .alias("exchange"),
        )
        .with_columns(pl.col("exchange").replace_strict(REPLACEMENT).alias("final_return"))
        # A security two companies held belongs to its latest one, which delisted it.
        .sort("security", "cik")
        .unique("security", keep="last", maintain_order=True)
        .select(FINAL_RETURNS_SCHEMA.keys())
        .cast(pl.Schema(FINAL_RETURNS_SCHEMA))
    )
