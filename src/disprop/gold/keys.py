"""Stable keys of Gold set items.

A passage's number changes whenever sectioning or the passage builder does, so a labeled passage
is known by its report and a hash of its section, heading and text, normalized as quotes are
compared; passages that are identical in all three are told apart by their order.
"""

import hashlib

import polars as pl

from disprop.extraction import normalize_text

KEY_LENGTH = 16


def passage_hash(section: str | None, heading: str | None, text: str) -> str:
    content = "\x1f".join(normalize_text(part or "") for part in (section, heading, text))
    return hashlib.sha256(content.encode()).hexdigest()[:KEY_LENGTH]


def with_passage_keys(passages: pl.DataFrame) -> pl.DataFrame:
    """Add `passage_key` to a report's or several reports' passages."""
    hashed = passages.sort("accession", "passage").with_columns(
        pl.struct("section", "heading", "text")
        .map_elements(
            lambda row: passage_hash(row["section"], row["heading"], row["text"]),
            return_dtype=pl.String,
        )
        .alias("_hash")
    )
    return hashed.with_columns(
        (
            pl.col("_hash")
            + "-"
            + pl.int_range(pl.len()).over("accession", "_hash").cast(pl.String)
        ).alias("passage_key")
    ).drop("_hash")
