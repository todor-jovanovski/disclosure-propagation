"""The place of dates in the calendar of trading sessions."""

import polars as pl


def with_ordinals(frame: pl.DataFrame, sessions: pl.DataFrame, column: str) -> pl.DataFrame:
    """Add the ordinal of the session on or after `column` as `<column>_ordinal`."""
    lookup = (
        sessions.select("session")
        .sort("session")
        .with_row_index("ordinal")
        .select(pl.col("session").alias(column), pl.col("ordinal").cast(pl.Int64))
        .rename({"ordinal": f"{column}_ordinal"})
    )
    return frame.sort(column).join_asof(lookup, on=column, strategy="forward")
