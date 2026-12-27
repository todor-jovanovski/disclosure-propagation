"""The final return of a stock whose exchange listing ended because its company failed (spec 3.2).

A stock's trades end at its last session on an exchange. For an acquired firm that is no loss of
information, since its last close already sits at the deal's terms. For a firm delisted for its
performance, trading goes on over the counter at much lower prices that no free source carries, so
leaving the last session's return as the final one would make failures look better than they were
(Shumway 1997). Such a delisting takes a replacement return on the session after its last one: the
mean return of performance delistings on its exchange, -30% on NYSE and NYSE American (Shumway
1997) and -55% on Nasdaq (Shumway and Warther 1999).

A delisting counts as one for performance when a delisting notice (Form 25) came with the stock's
last session, no record says it was merged or redeemed, and either the company reported a
bankruptcy (8-K Item 1.03) in the year before or the stock's last closes were below $1, the
exchanges' minimum bid. The exchange is the one that filed the notice, whose CIK starts the
notice's accession number; a notice the company filed itself (Form 25) takes the exchange of its
latest listing, and NYSE's milder return where neither says.
"""

import polars as pl

from disprop.steps.coverage import DELISTING_FORMS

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
