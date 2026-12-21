"""The product-similarity baseline network (spec 5.7), a replication of Hoberg and Phillips' TNIC.

Each 10-K's business description (Item 1) is reduced to its product vocabulary (Hoberg and
Phillips 2010, 2016): nouns, and proper nouns, which are words written capitalized at least 90%
of the times they occur within a sentence across the descriptions compared, leaving out function
words and places (countries, regions, nationalities, states and provinces) and any word in more
than a quarter of the descriptions. Nouns are WordNet 3.0's, a plural read as its singular, and a
word WordNet does not know counts as a noun, since product jargon (smartphone, biosimilar) is
younger than WordNet; a word it knows only as a verb, adjective or adverb, in any of its forms, is
not one. A description is a binary vector over the vocabulary, normalized to unit length, and two
firms' product similarity is the cosine of their vectors.

The network is computed as of each month's end from each Universe firm's latest 10-K accepted by
then and within 15 months, so it is lagged to filing dates rather than fiscal years. Two firms are
product-similarity peers when their similarity exceeds the threshold that makes the share of
related pairs equal the share of pairs within one SIC three-digit industry among the same firms
then, the calibration of TNIC-3. Unlike TNIC, pairs linked vertically by input-output tables are
kept, since the input-output baseline is deferred (docs/future-work.md).
"""

import math
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime, time
from functools import cache

import numpy as np
import polars as pl
from scipy import sparse

from disprop.documents import Block
from disprop.entities import term_list
from disprop.network import RENEWAL_MONTHS, add_months
from disprop.sources.edgar import EASTERN

PROPER_SHARE = 0.9
MAX_DOCUMENT_SHARE = 0.25
MIN_WORD_LENGTH = 3

BUSINESS_WORDS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    # A word of the business description as the vocabulary counts it: a noun's singular, else
    # the base form WordNet gives.
    "word": pl.String(),
    # Whether it can be a noun: WordNet has it as one, or does not know it.
    "noun": pl.Boolean(),
    # Its occurrences within sentences, where capitalization marks a proper noun, and how many of
    # them are capitalized; a sentence's first word and headings tell nothing.
    "mentions": pl.UInt32(),
    "capitalized": pl.UInt32(),
}

PRODUCT_PEERS_SCHEMA: dict[str, pl.DataType] = {
    # The month's end the network describes, known at the end of that day.
    "as_of": pl.Date(),
    # A pair of peers, the lower CIK first.
    "cik": pl.Int64(),
    "peer": pl.Int64(),
    "similarity": pl.Float64(),
    # The month's threshold and the share of SIC three-digit pairs it matches.
    "threshold": pl.Float64(),
    "sic3_share": pl.Float64(),
    "firms": pl.UInt32(),
}

# WordNet's detachment rules (morphy): a noun's plural endings, a verb's inflections and an
# adjective's comparisons, each with what replaces it.
_NOUN_ENDINGS = (
    ("ses", "s"), ("xes", "x"), ("zes", "z"), ("ches", "ch"), ("shes", "sh"), ("men", "man"),
    ("ies", "y"), ("s", ""),
)  # fmt: skip
_VERB_ENDINGS = (
    ("s", ""), ("ies", "y"), ("es", "e"), ("es", ""), ("ed", "e"), ("ed", ""), ("ing", "e"),
    ("ing", ""),
)  # fmt: skip
_ADJECTIVE_ENDINGS = (("er", ""), ("est", ""), ("er", "e"), ("est", "e"))
_TOKEN = re.compile(r"[A-Za-z]+")
# What ends a sentence or starts a list item between two words.
_BREAK = re.compile(r"[.!?:;\u2022\n]")


def _bases(word: str, endings: Iterable[tuple[str, str]]) -> Iterable[str]:
    return (
        word[: -len(suffix)] + replacement
        for suffix, replacement in endings
        if word.endswith(suffix) and len(word) > len(suffix)
    )


@cache
def vocabulary_word(word: str) -> tuple[str, bool]:
    """A lower-case word as the vocabulary counts it, and whether it can be a noun."""
    nouns = term_list("wordnet_nouns.txt")
    verbs, modifiers = term_list("wordnet_verbs.txt"), term_list("wordnet_modifiers.txt")
    if word in nouns:
        return word, True
    singular = next((base for base in _bases(word, _NOUN_ENDINGS) if base in nouns), None)
    if singular is not None:
        return singular, True
    if word in verbs or word in modifiers:
        return word, False
    verb = next((base for base in _bases(word, _VERB_ENDINGS) if base in verbs), None)
    if verb is not None:
        return verb, False
    modifier = next((base for base in _bases(word, _ADJECTIVE_ENDINGS) if base in modifiers), None)
    if modifier is not None:
        return modifier, False
    return word, True


def description_words(blocks: Iterable[Block]) -> list[tuple[str, bool, int, int]]:
    """The words of a business description: each word, whether it can be a noun, and its
    occurrences within sentences with how many are capitalized. Tables are left out."""
    excluded = term_list("general_terms.txt")
    found: dict[str, list[int]] = {}
    nouns: dict[str, bool] = {}
    for block in blocks:
        if block.table:
            continue
        previous = 0
        for number, match in enumerate(_TOKEN.finditer(block.text)):
            token = match.group(0)
            starts = (
                number == 0
                or block.bold
                or bool(_BREAK.search(block.text, previous, match.start()))
            )
            previous = match.end()
            lower = token.lower()
            if len(lower) < MIN_WORD_LENGTH or lower in excluded:
                continue
            word, noun = vocabulary_word(lower)
            counts = found.setdefault(word, [0, 0])
            nouns[word] = nouns.get(word, False) or noun
            if not starts:
                counts[0] += 1
                counts[1] += token[0].isupper()
    return [(word, nouns[word], counts[0], counts[1]) for word, counts in found.items()]


def current_reports(reports: pl.DataFrame, as_of: date) -> pl.DataFrame:
    """Each firm's latest report accepted by the end of `as_of` in Eastern time and within
    15 months (`cik`, `accession`)."""
    closed = datetime.combine(as_of, time.max, tzinfo=EASTERN).astimezone(UTC)
    earliest = add_months(closed, -RENEWAL_MONTHS)
    return (
        reports.filter(pl.col("accepted_at") <= closed, pl.col("accepted_at") > earliest)
        .sort("accepted_at", "accession")
        .unique("cik", keep="last")
        .select("cik", "accession")
    )


def sic3_share(industries: Iterable[str]) -> float:
    """The share of pairs of firms within one SIC three-digit industry."""
    counts: dict[str, int] = {}
    for industry in industries:
        counts[industry] = counts.get(industry, 0) + 1
    firms = sum(counts.values())
    if firms < 2:
        return 0.0
    return sum(math.comb(count, 2) for count in counts.values()) / math.comb(firms, 2)


def similarities(words: pl.DataFrame) -> tuple[list[int], np.ndarray]:
    """The firms and their product similarities from their description words (`cik`, `word`,
    `noun`, `mentions`, `capitalized`, one description per firm)."""
    firms = words.get_column("cik").n_unique()
    stats = words.group_by("word").agg(
        pl.col("cik").n_unique().alias("documents"),
        pl.col("noun").any(),
        pl.col("mentions").sum(),
        pl.col("capitalized").sum(),
    )
    proper = (pl.col("mentions") > 0) & (pl.col("capitalized") >= PROPER_SHARE * pl.col("mentions"))
    kept = stats.filter(
        pl.col("noun") | proper, pl.col("documents") <= MAX_DOCUMENT_SHARE * firms
    ).select("word")
    vectors = words.join(kept, on="word").select("cik", "word").unique()
    ciks = sorted(words.get_column("cik").unique().to_list())
    row_of = {cik: row for row, cik in enumerate(ciks)}
    column_of = {word: column for column, word in enumerate(kept.get_column("word").to_list())}
    rows = np.array([row_of[cik] for cik in vectors.get_column("cik").to_list()], dtype=np.int64)
    columns = np.array(
        [column_of[word] for word in vectors.get_column("word").to_list()], dtype=np.int64
    )
    matrix = sparse.csr_matrix(
        (np.ones(len(rows), dtype=np.float32), (rows, columns)),
        shape=(len(ciks), len(column_of)),
    )
    norms = np.sqrt(np.asarray(matrix.sum(axis=1)).ravel())
    inverse = np.divide(1.0, norms, out=np.zeros_like(norms), where=norms > 0)
    scaled = sparse.csr_matrix(sparse.diags(inverse.astype(np.float32)) @ matrix)
    return ciks, sparse.csr_matrix(scaled @ scaled.T).toarray()


def month_peers(words: pl.DataFrame, industries: Mapping[int, str], as_of: date) -> pl.DataFrame:
    """A month's product-similarity peers from its firms' description words and industries."""
    firms = words.filter(pl.col("cik").is_in(list(industries)))
    if firms.get_column("cik").n_unique() < 2:
        return pl.DataFrame(schema=PRODUCT_PEERS_SCHEMA)
    ciks, matrix = similarities(firms)
    share = sic3_share(industries[cik] for cik in ciks)
    upper = np.triu_indices(len(ciks), 1)
    values = matrix[upper]
    threshold = float(np.quantile(values, 1 - share)) if share > 0 else math.inf
    related = values > threshold
    first, second = upper[0][related], upper[1][related]
    return pl.DataFrame(
        {
            "as_of": [as_of] * len(first),
            "cik": [ciks[index] for index in first],
            "peer": [ciks[index] for index in second],
            "similarity": values[related],
            "threshold": [threshold] * len(first),
            "sic3_share": [share] * len(first),
            "firms": [len(ciks)] * len(first),
        },
        schema=PRODUCT_PEERS_SCHEMA,
    )


def month_ends(year: int, last: date) -> list[date]:
    """The last days of a year's months, through `last`."""
    ends = [date(year + month // 12, month % 12 + 1, 1) for month in range(1, 13)]
    return [day for day in (date.fromordinal(end.toordinal() - 1) for end in ends) if day <= last]


def peers_at(peers: pl.DataFrame, moments: pl.DataFrame) -> pl.DataFrame:
    """Whether each pair of `moments` (`cik`, `peer`, `moment`) were product-similarity peers in
    the latest month that had closed before the moment, with their similarity then."""
    months = peers.select("as_of").unique().sort("as_of")
    keyed = moments.with_row_index("_row").with_columns(
        pl.min_horizontal("cik", "peer").alias("_low"),
        pl.max_horizontal("cik", "peer").alias("_high"),
        pl.col("moment").dt.convert_time_zone(EASTERN.key).dt.date().alias("_day"),
    )
    dated = (
        keyed.sort("_day")
        .join_asof(
            months.with_columns(pl.col("as_of").alias("_month")),
            left_on="_day",
            right_on="as_of",
            strategy="backward",
            allow_exact_matches=False,
        )
        .drop("as_of")
    )
    found = dated.join(
        peers.select(
            pl.col("as_of").alias("_month"),
            pl.col("cik").alias("_low"),
            pl.col("peer").alias("_high"),
            "similarity",
        ),
        on=["_month", "_low", "_high"],
        how="left",
    )
    return (
        found.sort("_row")
        .with_columns(pl.col("similarity").is_not_null().alias("product_peer"))
        .drop("_row", "_low", "_high", "_day")
        .rename({"_month": "as_of"})
    )
