"""Each company's share count, at its right scale (spec 3.2).

A count comes from the cover page of a filing, else from its balance sheet, else from the weighted
average behind its earnings per share. Some are wrong by far:

- Tagged a thousand or a million times too large or too small, by stating thousands as units or
  scaling them twice: Yum Brands in October 2016, Edison International in February 2020 and Arthur
  J. Gallagher in May 2020, which would have been worth 20 quadrillion dollars until August; and
  every count of Tempus AI and EHang, which state thousands throughout.
- Of a shell before its listing, such as the 100 shares of Planet Fitness, Baker Hughes and Chewy.

The trading tells. On half of all company-days between 0.3% and 1% of a company changes hands, and
a count off by a thousand makes that a few shares in a million, or several times the company. So a
count that differs from the one before it by a power of a thousand is taken at the scale whose
turnover is the more usual, a turnover that no company has corrects the scale by itself, and a
count that no scale explains is not the company's: the next kind of count in the filing takes its
place, and without one the company's size is unknown.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

import polars as pl

# Share counts by preference when several are reported in one filing.
SHARE_CONCEPTS = {
    "EntityCommonStockSharesOutstanding": 0,
    "CommonStockSharesOutstanding": 1,
    "WeightedAverageNumberOfSharesOutstandingBasic": 2,
}
# The decimal logarithm of a day's usual turnover: the dollar volume over the capitalization. The
# first sessions of a listing trade ten times as much.
TYPICAL_TURNOVER = -2.3
FIRST_SESSIONS = 20
FIRST_TURNOVER = -1.3
# How far from it, in decimal logarithms, a turnover is still usual.
USUAL = 1.5
# How far a ratio of two counts may be from a power of a thousand, in decimal logarithms.
TOLERANCE = 0.3
# More of a company than this never changes hands on a usual day. Where three times the company
# would, and a thousand times the count makes that usual, the count is in thousands, unless it is
# the few hundred shares of a shell.
LARGEST_TURNOVER = -0.3
LARGEST_OF_FIRST = 1.0
IN_THOUSANDS = 0.5
FEWEST_THOUSANDS = 1_000
# Nor does less than this, which is more for a company worth more than ten billion dollars.
SMALLEST_TURNOVER = -6.2
SMALLEST_OF_LARGE = -4.8
LARGE_COMPANY = 1e10
# Sessions over which a company's usual dollar volume is the median: a year, since a small company
# in the news can turn over in a day for months.
USUAL_SESSIONS = 250


@dataclass(frozen=True)
class Market:
    """What a company's trading said when a count was first used: its price per share, its usual
    dollar volume and how many sessions that is the median of."""

    price: float
    volume: float
    sessions: int

    def turnover(self, shares: float) -> float:
        return math.log10(self.volume / (shares * self.price))

    def oddness(self, shares: float) -> float:
        """How far the turnover a count implies is from the typical one."""
        typical = FIRST_TURNOVER if self.sessions < FIRST_SESSIONS else TYPICAL_TURNOVER
        return abs(self.turnover(shares) - typical)

    def too_many(self, shares: float) -> bool:
        large = shares * self.price > LARGE_COMPANY
        return self.turnover(shares) < (SMALLEST_OF_LARGE if large else SMALLEST_TURNOVER)

    def too_few(self, shares: float) -> bool:
        first = self.sessions < FIRST_SESSIONS
        return self.turnover(shares) > (LARGEST_OF_FIRST if first else LARGEST_TURNOVER)

    def in_thousands(self, shares: float) -> bool:
        return (
            shares >= FEWEST_THOUSANDS
            and self.turnover(shares) > IN_THOUSANDS
            and self.oddness(shares * 1000) < USUAL
        )


def _at_scale(count: float, before: float | None, market: Market | None) -> float | None:
    """A count at its right scale, or None for one that is not the company's; `before` is the
    company's last count."""
    ratio = 0.0 if before is None else math.log10(count / before)
    thousands = round(ratio / 3)
    apart = thousands != 0 and abs(ratio - 3 * thousands) < TOLERANCE
    as_before = count / 1000**thousands
    if market is None:
        # Without trades to tell, the count before stands.
        return as_before if apart else count
    chosen = as_before if apart and market.oddness(as_before) < market.oddness(count) else count
    while market.too_many(chosen):
        chosen /= 1000
    # A company in the news can turn over in a day, but its count is much the one before's.
    if before is not None and abs(math.log10(chosen / before)) < USUAL:
        return chosen
    if market.too_few(chosen):
        return chosen * 1000 if market.in_thousands(chosen) else None
    return chosen


def at_scale(
    filings: Sequence[tuple[Sequence[float], Market | None]],
) -> list[float | None]:
    """A company's share count in each of its filings, in order. Each holds its counts by
    preference, with the market of the first session they are used for, where there is one."""
    found: list[float | None] = []
    before: float | None = None
    for counts, market in filings:
        scaled = (_at_scale(count, before, market) for count in counts)
        chosen = next((count for count in scaled if count is not None), None)
        found.append(chosen)
        before = before if chosen is None else chosen
    return found


def reported_counts(facts: pl.DataFrame, filings: pl.DataFrame) -> pl.DataFrame:
    """The counts in each filing, the latest of each concept, by preference (`cik`, `known_at`,
    `counts`), timed by the filing's acceptance."""
    accepted = filings.select("accession", "accepted_at")
    return (
        facts.filter(
            pl.col("concept").is_in(list(SHARE_CONCEPTS)),
            pl.col("unit") == "shares",
            pl.col("value") > 0,
        )
        .join(accepted, on="accession", how="left")
        .with_columns(
            pl.coalesce(
                "accepted_at",
                # Filings outside the filings table are known by the end of their filing date.
                (
                    pl.col("filed").cast(pl.Datetime("us")) + pl.duration(days=1)
                ).dt.replace_time_zone("UTC"),
            ).alias("known_at"),
            pl.col("concept").replace_strict(SHARE_CONCEPTS).alias("preference"),
        )
        .sort("cik", "known_at", "preference", "period_end", descending=[False, False, False, True])
        .unique(["cik", "known_at", "preference"], keep="first", maintain_order=True)
        .group_by("cik", "known_at", maintain_order=True)
        .agg(pl.col("value").alias("counts"))
    )


def share_history(counts: pl.DataFrame, sizes: pl.DataFrame) -> pl.DataFrame:
    """Each company's dated share count at its right scale (`cik`, `known_at`, `shares`), without
    the filings that state none that is the company's.

    `counts` are the `reported_counts`, and `sizes` each company's `price_per_share` and
    `dollar_volume` by `session`. A filing is judged by the first session it is used for, the first
    that starts after it was known.
    """
    usual = (
        sizes.sort("cik", "session")
        .select(
            "cik",
            pl.col("session").cast(pl.Datetime("us", "UTC")).alias("from"),
            "price_per_share",
            pl.col("dollar_volume")
            .rolling_median(USUAL_SESSIONS, min_samples=1)
            .over("cik")
            .alias("usual"),
            # A company that trades when the prices begin did so before.
            pl.when(pl.col("session").min().over("cik") == pl.col("session").min())
            .then(FIRST_SESSIONS)
            .otherwise(pl.int_range(1, pl.len() + 1).over("cik"))
            .alias("sessions"),
        )
        .sort("from")
    )
    judged = (
        counts.sort("known_at")
        .join_asof(
            usual,
            left_on="known_at",
            right_on="from",
            by="cik",
            strategy="forward",
            allow_exact_matches=False,
            check_sortedness=False,
        )
        .sort("cik", "known_at")
    )
    shares: list[float | None] = []
    for _, group in judged.group_by("cik", maintain_order=True):
        shares += at_scale(
            [
                (counts, Market(price, usual, sessions) if price and usual else None)
                for counts, price, usual, sessions in group.select(
                    "counts", "price_per_share", "usual", "sessions"
                ).iter_rows()
            ]
        )
    return (
        judged.select("cik", "known_at")
        .with_columns(pl.Series("shares", shares, dtype=pl.Float64))
        .drop_nulls("shares")
    )
