"""When companies were delisted, and what the shares of those that failed returned (spec 3.2).

A delisting notice (Form 25) covers one class of securities. A company that stays listed files one
for a matured note, an expired warrant or a move to another exchange, often followed by the
deregistration (Form 15) of a class or a subsidiary, so filings alone would strike Micron, JPMorgan
and some two hundred others off. A company is delisted when a notice and a deregistration within
four months of it are filed and its shares have stopped trading, which is known at a moment once
both are filed and five sessions have passed without a trade, until the shares trade again.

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
# Sessions without a trade after which a company's shares have stopped trading.
SILENT_SESSIONS = 5

DELISTINGS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    # The notice that first showed it.
    "notice": pl.Datetime("us", "UTC"),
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
    """The stretches in which each company's shares did not trade: their last session before it
    (null before the first), its close, when SILENT_SESSIONS had passed, and the close of the
    session that ended it (null while it lasts). `sessions` ends with the store's trades."""
    calendar = sessions.sort("session").select(
        pl.int_range(pl.len()).alias("number"), "session", "close_at"
    )
    trades = traded.join(calendar, on="session").sort("cik", "number")
    silences = (
        trades.with_columns(
            pl.col("number").shift(-1).over("cik").alias("next_number"),
            pl.col("close_at").shift(-1).over("cik").alias("resumed_at"),
        )
        .filter(
            (pl.col("next_number") - pl.col("number")).fill_null(SILENT_SESSIONS + 1)
            > SILENT_SESSIONS
        )
        # A silence the store's sessions do not cover yet finds no session here.
        .join(
            calendar.select(
                pl.col("number") - SILENT_SESSIONS, pl.col("close_at").alias("silent_at")
            ),
            on="number",
        )
        .select(
            "cik", pl.col("session").alias("last_session"), "close_at", "silent_at", "resumed_at"
        )
    )
    unlisted = trades.group_by("cik").agg(pl.col("close_at").min().alias("resumed_at"))
    return pl.concat([silences, unlisted], how="diagonal")


def delistings(filings: pl.DataFrame, traded: pl.DataFrame, sessions: pl.DataFrame) -> pl.DataFrame:
    """Every company's delistings, each from when it was known until the shares traded again.

    `filings` holds each company's `form` and `accepted_at`, `traded` the sessions its shares
    traded (`cik`, `session`) and `sessions` the calendar (`session`, `close_at`). Cut to what was
    known at a moment, the three give the same delistings for every moment up to it.
    """
    notices = confirmed_notices(filings)
    held = sessions.filter(pl.col("session") <= traded.get_column("session").max())
    trades = traded.select("cik", "session").unique().join(notices, on="cik", how="semi")
    silent = notices.join(_silences(trades, held), on="cik", how="left").with_columns(
        pl.max_horizontal("confirmed_at", "silent_at").alias("delisted_from")
    )
    _, after = DEREGISTRATION_WINDOW
    return (
        silent.filter(
            pl.col("last_session").is_null()
            | (pl.col("last_session") <= (pl.col("notice") + after).dt.date()),
            pl.col("resumed_at").is_null() | (pl.col("resumed_at") > pl.col("delisted_from")),
        )
        .sort("delisted_from", "notice")
        .group_by("cik", "last_session")
        .agg(
            pl.col("notice").first(),
            pl.coalesce("close_at", "notice").first().alias("ended_at"),
            pl.col("delisted_from").first(),
            pl.col("resumed_at").first().alias("delisted_to"),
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
