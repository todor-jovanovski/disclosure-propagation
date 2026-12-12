"""Price context for the app's charts: adjusted closes, and what today's holdings were worth.

A company's closes are adjusted for the splits and distributions since each session by chaining its
total returns back from the latest close, so the latest point is the actual close and a split shows
no cliff. A close before a session whose return is unknown cannot be adjusted, so a series starts
there. Nothing here marks an Event: the charts are price context, never an Event's reaction.
"""

import polars as pl


def adjusted_closes(prices: pl.DataFrame) -> pl.DataFrame:
    """(cik, session, close) from (cik, session, close, ret), each company's closes adjusted to its
    latest one."""
    growth_after = (1 + pl.col("ret")).shift(-1).fill_null(1.0)
    return (
        prices.sort("cik", "session")
        .with_columns(pl.col("ret").is_null().cum_sum().over("cik").alias("segment"))
        .filter(pl.col("segment") == pl.col("segment").max().over("cik"))
        .with_columns(growth_after.reverse().cum_prod().reverse().over("cik").alias("growth"))
        .select(
            "cik",
            "session",
            (pl.col("close").last().over("cik") / pl.col("growth")).alias("close"),
        )
    )


def holdings_values(closes: pl.DataFrame, shares: dict[int, float]) -> pl.DataFrame:
    """(session, value) of the holdings at each session on which every one of them has a close,
    from adjusted (cik, session, close)."""
    held = pl.DataFrame(
        {"cik": list(shares), "shares": list(shares.values())},
        schema={"cik": pl.Int64, "shares": pl.Float64},
    )
    return (
        closes.join(held, on="cik")
        .group_by("session")
        .agg(
            pl.len().alias("priced"),
            (pl.col("close") * pl.col("shares")).sum().alias("value"),
        )
        .filter(pl.col("priced") == len(shares))
        .select("session", "value")
        .sort("session")
    )
