"""Share changes: on which session a split, stock dividend or exchange of shares took effect.

A change by a factor (new shares per old share) divides the price by it, so it took effect on the
session whose move it explains: applied there, it leaves the price closer to unchanged, at the open
or the close, than without it. Alpaca's records are matched to securities by symbol, but they also
list splits that never happened (New Senior's 1-for-4 of 15 November 2018), splits a few sessions
off the day the price moved (AI Financial's 1-for-20, listed for 19 May 2025 and effective on 21
May), the same split twice, splits under a symbol the security took only years later (Bonanza
Creek's exchange of shares out of bankruptcy in 2017, under CIVI), and spin-offs as reverse splits
whose ratio is the new company's shares per share (Spirit Realty's SMTA on 1 June 2018). A record
therefore changes the share count only where the price confirms it within a few sessions of its
date, unless it is too small to move the price beyond a session's noise. An unconfirmed reverse
split into a fraction of a share is such a spin-off, whose value is unknown, while a confirmed one
is a consolidation (Unilever's eight shares for nine at the Magnum demerger in 2025).

Splits Alpaca never lists show in the company's XBRL facts: a later filing reports an earlier
period's share counts and earnings per share restated by the split's ratio (Apple's weighted shares
of fiscal 2019, 4.6 billion in its 2019 annual report and 18.5 billion in its 2020 one). A restated
ratio applies on the session between the two filings that it explains at the open as closely as a
split's own day would, where no recorded change falls between them (which they would restate) and
several facts agree, a share count among them, since earnings per share are restated for other
reasons too.
"""

import polars as pl

SPLIT_KINDS = ("forward_split", "reverse_split")
STOCK_DIVIDEND = "stock_dividend"
# A share-for-share merger into a security that goes on trading as the same one: a redomicile, a
# mutual holding company's second step, or an ADS becoming its ordinary share (AstraZeneca's two
# for one share on 2 February 2026).
STOCK_MERGER = "stock_merger"
SHARE_KINDS = (*SPLIT_KINDS, STOCK_DIVIDEND, STOCK_MERGER)
# A change of at most this factor moves the price less than a session's noise can, so it is taken
# on its recorded date.
MIN_CONFIRMED_FACTOR = 1.25
# Traded sessions before and after a record's date on which the price may confirm it.
SESSIONS_BEFORE = 2
SESSIONS_AFTER = 5
# Restated facts whose values differ by at least this factor, and the days around the two filings
# in which the split they imply may fall.
MIN_RESTATED_FACTOR = 1.5
RESTATEMENT_SLACK_DAYS = 5
# A restated ratio applies only where at least this many facts, a share count among them, agree,
# and where it leaves the session's move within this share of its own size, at the open as well:
# a genuine move in a year-long window can match a loose ratio, a split shows before any trade.
MIN_RESTATED_FACTS = 2
MAX_RESTATED_RESIDUAL = 0.15
# A blank check's merger restates the private target's earlier share counts by the exchange ratio,
# often for a single period (TenX Keane's into Citius Oncology's, by 14, on 13 August 2024, when
# the price fell 92%), so a former blank check's restated ratio needs one fact more.
MIN_RESTATED_FACTS_AFTER_BLANK_CHECK = 3
# How near, in log points, a restated ratio must be to a split's: a whole number, or a ratio of
# whole numbers up to 5 (3-for-2, 5-for-4, 5-for-2).
RATIO_TOLERANCE = 0.02
MAX_RATIO_TERM = 5
SHARE_CONCEPTS = (
    "WeightedAverageNumberOfSharesOutstandingBasic",
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "CommonStockSharesOutstanding",
)
EPS_CONCEPTS = (
    "EarningsPerShareBasic",
    "EarningsPerShareDiluted",
    "EarningsPerShareBasicAndDiluted",
    "BasicEarningsLossPerShare",
    "DilutedEarningsLossPerShare",
)


def moves(traded: pl.DataFrame) -> pl.DataFrame:
    """Each traded session's log move from the previous close, at the open (`lg`) and the close
    (`lq`), with what a share received that session added back.

    `traded` holds (security, session, session_ordinal, open, close, distribution), the
    distribution being cash and spun-off shares per share, null where unknown, so that a special
    dividend's drop in price (Dr Pepper Snapple's $103.75 in 2018) is not taken for a split.
    """
    previous = pl.col("close").shift(1).over("security")
    return traded.sort("security", "session").select(
        "security",
        "session",
        "session_ordinal",
        ((pl.col("close") + pl.col("distribution")) / previous).log().alias("lq"),
        ((pl.col("open") + pl.col("distribution")) / previous).log().alias("lg"),
    )


def _distance(factor: pl.Expr) -> pl.Expr:
    """How far the session's move stays from none, in log points, once divided by `factor`."""
    shift = factor.log()
    return pl.min_horizontal((pl.col("lq") + shift).abs(), (pl.col("lg") + shift).abs())


def _confirmed(factor: pl.Expr) -> pl.Expr:
    return _distance(factor) < factor.log().abs() / 2


def _small(factor: pl.Expr) -> pl.Expr:
    return factor.log().abs() <= pl.lit(MIN_CONFIRMED_FACTOR).log()


def recorded_changes(
    records: pl.DataFrame, candidates: pl.DataFrame, session_moves: pl.DataFrame
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The share changes of Alpaca's records, and the sessions of spin-offs recorded as splits.

    `records` holds one row per record (id, kind, effective_date, old_rate, new_rate, rate) and
    `candidates` the securities each may belong to, (id, security, session, priority): the first
    session the security traded on or after the date, and 0 for the symbol's holder on the date,
    1 for the security that held it until then, 2 for one that held it at another time. A record
    goes to the candidates of the first priority whose price confirms it, or if it is too small to
    confirm, to those that held the symbol by its date; identical records of one security count
    once, and records on one session multiply.
    """
    factor = (
        pl.when(pl.col("kind") == STOCK_DIVIDEND)
        .then(pl.col("rate"))
        .otherwise(pl.col("new_rate") / pl.col("old_rate"))
    )
    spin_off = (pl.col("kind") == "reverse_split") & (pl.col("new_rate") < 1)
    listed = (
        records.with_columns(
            factor.alias("factor"),
            spin_off.alias("spin_off"),
            (pl.col("kind") == STOCK_MERGER).alias("merger"),
        )
        .join(candidates, on="id")
        # Alpaca records a split paid as a stock dividend under both kinds, some records twice.
        .with_columns(pl.col("factor").round(6).alias("rounded"))
        .unique(["security", "effective_date", "rounded"], keep="first", maintain_order=True)
        .group_by("security", "session", "priority")
        .agg(
            pl.col("factor").product(),
            pl.col("spin_off").all(),
            pl.col("merger").any(),
            pl.col("id").sort().first().alias("change"),
        )
        .join(
            session_moves.select("security", "session", pl.col("session_ordinal").alias("listed")),
            on=["security", "session"],
        )
        .rename({"session": "listed_session"})
    )
    window = (
        listed.join(session_moves, on="security")
        .filter(
            pl.col("session_ordinal").is_between(
                pl.col("listed") - SESSIONS_BEFORE, pl.col("listed") + SESSIONS_AFTER
            )
        )
        .with_columns(
            _distance(pl.col("factor")).alias("distance"),
            (pl.col("session") == pl.col("listed_session")).alias("on_date"),
        )
    )
    # A merger record also lists the acquiree's last session, so it must show in the price.
    taken_on_date = (
        _small(pl.col("factor")) & pl.col("on_date") & (pl.col("priority") < 2) & ~pl.col("merger")
    )
    confirmed = (
        window.filter(_confirmed(pl.col("factor")) | taken_on_date)
        # Every candidate of the first priority that confirms it: two securities can carry the
        # same trades (Pagaya's, found as PGY and as its blank check's EJFA).
        .filter(pl.col("priority") == pl.col("priority").min().over("change"))
        .sort("change", "security", pl.col("on_date").not_(), "distance")
        .unique(["change", "security"], keep="first")
    )
    unconfirmed = listed.join(confirmed.select("change"), on="change", how="anti").filter(
        pl.col("priority") < 2
    )
    # Records of one change on different dates can land on one session (AI Financial's split and
    # its redomicile, both 1-for-20).
    changes = (
        confirmed.with_columns(pl.col("factor").round(6).alias("rounded"))
        .unique(["security", "session", "rounded"], keep="first")
        .select("security", "session", "factor")
    )
    spin_offs = unconfirmed.filter("spin_off").select(
        "security", pl.col("listed_session").alias("session")
    )
    return changes, spin_offs.unique()


def _simple_ratio(ratio: pl.Expr) -> pl.Expr:
    """The split ratio, new shares per old, that `ratio` rounds to, or null."""
    up = pl.when(ratio >= 1).then(ratio).otherwise(1 / ratio)
    near = []
    for denominator in range(1, MAX_RATIO_TERM):
        numerator = (up * denominator).round()
        option = numerator / denominator
        near.append(
            pl.when(
                (option > 1)
                & ((option / up).log().abs() < RATIO_TOLERANCE)
                & ((denominator == 1) | (numerator <= MAX_RATIO_TERM))
            ).then(option)
        )
    snapped = pl.coalesce(near)
    return pl.when(ratio >= 1).then(snapped).otherwise(1 / snapped)


def restated_ratios(facts: pl.DataFrame) -> pl.DataFrame:
    """Splits implied by facts that a later filing reports again, scaled by a split's ratio.

    `facts` holds XBRL facts (cik, concept, unit, period_start, period_end, value, accession,
    filed). Returns (cik, concept, factor, after, before): the new shares per old share and the
    filing dates between which the split took effect.
    """
    fact = ["cik", "concept", "unit", "period_start", "period_end"]
    shares = pl.col("concept").is_in(SHARE_CONCEPTS) & (pl.col("unit") == "shares")
    per_share = pl.col("concept").is_in(EPS_CONCEPTS) & pl.col("unit").str.ends_with("/shares")
    restated = (
        facts.filter(shares | per_share, pl.col("value") != 0)
        .unique([*fact, "accession"], keep="first")
        .sort(*fact, "filed", "accession")
        .with_columns(
            pl.col("value").shift(1).over(fact).alias("earlier"),
            pl.col("filed").shift(1).over(fact).alias("after"),
        )
        .filter(pl.col("earlier").is_not_null(), pl.col("filed") > pl.col("after"))
        .with_columns(
            pl.when(shares)
            .then(pl.col("value") / pl.col("earlier"))
            .otherwise(pl.col("earlier") / pl.col("value"))
            .alias("ratio")
        )
        .filter(
            pl.col("ratio") > 0,
            pl.col("ratio").log().abs() >= pl.lit(MIN_RESTATED_FACTOR).log() - RATIO_TOLERANCE,
        )
    )
    return (
        restated.with_columns(_simple_ratio(pl.col("ratio")).alias("factor"))
        .drop_nulls("factor")
        .select("cik", "concept", "factor", "after", pl.col("filed").alias("before"))
    )


def restated_changes(
    restated: pl.DataFrame,
    owned: pl.DataFrame,
    session_moves: pl.DataFrame,
    recorded: pl.DataFrame,
    blank_checks: pl.DataFrame,
) -> pl.DataFrame:
    """The share changes that restated facts imply where no record applies.

    `restated` holds (cik, concept, factor, after, before), `owned` each company's securities
    (cik, security), `session_moves` the moves left once the recorded changes apply, `recorded`
    those changes (security, session, factor), and `blank_checks` the companies that ever were one
    (cik). A fact whose filings bracket a recorded change restates that change. Each other fact
    supports the session between its filings that its ratio best explains, confirmed at the open
    and within MAX_RESTATED_RESIDUAL; a session takes the ratio most facts support, if enough do
    and a share count is among them.
    """
    slack = pl.duration(days=RESTATEMENT_SLACK_DAYS)
    windows = (
        restated.join(owned, on="cik")
        .with_columns(
            (pl.col("after") - slack).alias("start"), (pl.col("before") + slack).alias("end")
        )
        .with_row_index("fact")
    )
    explained = (
        windows.join(recorded.select("security", "session"), on="security")
        .filter(pl.col("session").is_between(pl.col("start"), pl.col("end")))
        .select("fact")
        .unique()
    )
    shift = pl.col("factor").log()
    at_open = (pl.col("lg") + shift).abs() < shift.abs() / 2
    best = (
        windows.join(explained, on="fact", how="anti")
        .join(session_moves, on="security")
        .filter(pl.col("session").is_between(pl.col("start"), pl.col("end")), at_open)
        .with_columns(_distance(pl.col("factor")).alias("distance"))
        .filter(pl.col("distance") < shift.abs() * MAX_RESTATED_RESIDUAL)
        .sort("fact", "distance")
        .unique("fact", keep="first")
    )
    required = (
        pl.when(pl.col("cik").is_in(blank_checks.get_column("cik").implode()))
        .then(MIN_RESTATED_FACTS_AFTER_BLANK_CHECK)
        .otherwise(MIN_RESTATED_FACTS)
    )
    return (
        best.group_by("cik", "security", "session", "factor")
        .agg(
            pl.len().alias("support"),
            pl.col("concept").is_in(SHARE_CONCEPTS).any().alias("shares"),
            pl.col("distance").min(),
        )
        .filter(pl.col("support") >= required, "shares")
        .sort(
            "security",
            "session",
            "support",
            "distance",
            descending=[False, False, True, False],
        )
        .unique(["security", "session"], keep="first")
        .select("security", "session", "factor")
    )
