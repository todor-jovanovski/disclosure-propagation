"""News headlines, a Context feed (spec 3.1, 16.1): which company each headline is about.

Alpaca's news, from fiscal.ai, tags each article with one symbol of any market and no exchange, so
a symbol alone does not tell the company: on 4 November 2026, 123 of the 1,620 articles tagged
with a US company's symbol were about another company of that symbol elsewhere, such as Kaufman &
Broad's KOF or LINK Mobility's LINK. A headline counts for a company only if its symbol was one of
the company's tickers then and its headline or summary names the company: one of its names, short
forms or first words known when it was published, as whole words, a space in a name optional
("ExxonMobil"). Acronyms and tickers do not count, since they collide across markets as the
symbols do (UCB is a US bank and a Belgian drug maker).
"""

import re
from collections.abc import Iterable, Sequence
from datetime import datetime

import polars as pl

from disprop.steps.listings import normalize_symbol

# The alias kinds a headline must name its company by.
NAME_KINDS = ("name", "short_name", "first_word")

COMPANY_HEADLINES_SCHEMA: dict[str, pl.DataType] = {
    "id": pl.Int64(),
    "cik": pl.Int64(),
    "symbol": pl.String(),
    # When the headline was published, its Knowledge time.
    "created_at": pl.Datetime("us", "UTC"),
}

_APOSTROPHE = re.compile(r"['\u2019`]")
_POSSESSIVE = re.compile(r"['\u2019]s\b")
_NOT_WORD = re.compile(r"[^0-9a-z]+")


def text_keys(text: str) -> tuple[str, str]:
    """Text as names are found in it: case folded, "&" read as "and" and punctuation as spaces,
    once with apostrophes dropped ("McDonald's" reads "mcdonalds") and once without a possessive
    ("Meta's" reads "meta")."""
    folded = text.casefold().replace("&", " and ")
    dropped = _APOSTROPHE.sub("", folded)
    possessive = _APOSTROPHE.sub("", _POSSESSIVE.sub("", folded))
    return _words(dropped), _words(possessive)


def _words(text: str) -> str:
    return " ".join(_NOT_WORD.sub(" ", text).split())


def names_any(text: str, keys: Iterable[str]) -> bool:
    """Whether normalized text holds one of the names, as whole words, each space optional."""
    padded = f" {text} "
    for key in keys:
        words = key.split()
        if not words:
            continue
        if f" {key} " in padded:
            return True
        if len(words) > 1 and re.search(r"\b" + r"\s?".join(map(re.escape, words)) + r"\b", text):
            return True
    return False


def company_headlines(
    headlines: pl.DataFrame, listings: pl.DataFrame, names: pl.DataFrame
) -> pl.DataFrame:
    """Each headline with the company it is about, if any.

    `headlines` holds the news (`id`, `created_at`, `headline`, `summary`, `symbols`); `listings`
    the ticker history (`cik`, `symbol`, `first_seen`, `ended_at`); `names` the companies' name
    aliases (`cik`, `key`, `known_at`).
    """
    tagged = (
        headlines.select("id", "created_at", "headline", "summary", "symbols")
        .explode("symbols")
        .drop_nulls("symbols")
        .with_columns(
            pl.col("symbols").map_elements(normalize_symbol, return_dtype=pl.String).alias("symbol")
        )
    )
    held = tagged.join(
        listings.select("cik", "symbol", "first_seen", "ended_at"), on="symbol"
    ).filter(
        pl.col("first_seen") <= pl.col("created_at"),
        pl.col("ended_at").is_null() | (pl.col("ended_at") > pl.col("created_at")),
    )
    known: dict[int, list[tuple[str, datetime | None]]] = {}
    for cik, key, known_at in names.select("cik", "key", "known_at").iter_rows():
        known.setdefault(cik, []).append((key, known_at))
    rows = [
        {"id": article, "cik": cik, "symbol": symbol, "created_at": created_at}
        for article, cik, symbol, created_at, headline, summary in held.select(
            "id", "cik", "symbol", "created_at", "headline", "summary"
        ).iter_rows()
        if any(
            names_any(text, _known_keys(known.get(cik, []), created_at))
            for text in text_keys(f"{headline} {summary or ''}")
        )
    ]
    return (
        pl.DataFrame(rows, schema=COMPANY_HEADLINES_SCHEMA)
        .unique(["id", "cik"])
        .sort("created_at", "id", "cik")
    )


def _known_keys(keys: Sequence[tuple[str, datetime | None]], moment: datetime) -> list[str]:
    return [key for key, known_at in keys if known_at is None or known_at <= moment]
