"""Source Event and Target pairs, with their Control pairs (spec 10), as known at each Event.

An Event's Targets are the Listed firms linked to its Source by a Link open at the Event's first
acceptance, the Release moment. Whether a Link is open then depends only on what was known then:
its renewals are known when the reports that make them are filed, so the periods computed from all
evidence agree with those computed from the evidence known at the moment, but a delisting ends a
firm's Links at its notice only once a deregistration confirms it, which may come months later.
So Links are open by their renewal periods, unless a firm's delisting was confirmed by then.

A Target's role is its relation to the Source: its Supplier, its Customer or its Competitor. Each
Link attribute is the strongest of the two sides' latest evidence known at the moment.

Each linked pair gets ranked candidates for its Control pairs: Universe firms of the Target's SIC
three-digit industry on Day 0, unlinked to the Source, priced at $5 or more at the close before
Day 0, without an Event of their own overlapping the Source's Announcement window, nearest in log
market capitalization within 0.5. Five are ranked, so that the first three that also traded on
Day 0, which only the outcomes may see, form the Control pairs. Nothing here reads a return.

Every pair also says whether its firm had news of its own in the window, which one robustness run
removes: an 8-K or 6-K of any item it filed that the market could first react to inside the
window, and a headline about it published from the close before the window through the window's
close, known only for windows that start once the headlines do (29 April 2026), since Alpaca's
news has no earlier archive.
"""

from datetime import timedelta

import polars as pl

from disprop.network import LEVELS
from disprop.steps.coverage import DELISTING_FORMS, DEREGISTRATION_FORMS, DEREGISTRATION_WINDOW

CONTROL_TOLERANCE = 0.5
CONTROLS = 3
CONTROL_CANDIDATES = 5
MIN_PRICE = 5.0

PAIRS_SCHEMA: dict[str, pl.DataType] = {
    "event_id": pl.String(),
    "source_cik": pl.Int64(),
    "cik": pl.Int64(),
    # supplier, customer or competitor: the Target's relation to the Source; control otherwise.
    "role": pl.String(),
    "link_id": pl.String(),
    # A control firm's linked Target, and its rank among the candidates (1 is the nearest).
    "matched_cik": pl.Int64(),
    "rank": pl.Int32(),
    "size_distance": pl.Float64(),
    "flow": pl.String(),
    "revenue_share": pl.Float64(),
    **{attribute: pl.String() for attribute in LEVELS},
    "disclosed_by_source": pl.Boolean(),
    "disclosed_by_target": pl.Boolean(),
    "own_event": pl.Boolean(),
    # News of its own in the window: a filing of any item, and a headline (null before they start).
    "own_filing": pl.Boolean(),
    "own_headline": pl.Boolean(),
}
# The forms of a firm's own filed news.
NEWS_FORMS = ("8-K", "6-K")


def confirmed_delistings(filings: pl.DataFrame) -> pl.DataFrame:
    """Each delisting notice that a deregistration followed, with when that was known (`cik`,
    `notice`, `confirmed_at`)."""
    notices = filings.filter(pl.col("form").is_in(DELISTING_FORMS)).select(
        "cik", pl.col("accepted_at").alias("notice")
    )
    deregistrations = filings.filter(pl.col("form").is_in(DEREGISTRATION_FORMS)).select(
        "cik", pl.col("accepted_at").alias("deregistered")
    )
    return (
        notices.join(deregistrations, on="cik")
        .filter(
            pl.col("deregistered").is_between(
                pl.col("notice") - timedelta(days=30), pl.col("notice") + DEREGISTRATION_WINDOW
            )
        )
        .group_by("cik", "notice")
        .agg(pl.max_horizontal("notice", "deregistered").min().alias("confirmed_at"))
    )


def _ended_by(rows: pl.DataFrame, delistings: pl.DataFrame, column: str) -> pl.Series:
    """Whether the firm in `column` had a delisting confirmed by each row's moment."""
    ended = (
        rows.select("_row", pl.col(column).alias("cik"), "moment")
        .join(delistings, on="cik")
        .filter(pl.col("confirmed_at") <= pl.col("moment"), pl.col("notice") <= pl.col("moment"))
        .get_column("_row")
        .unique()
    )
    return rows.get_column("_row").is_in(ended.implode())


def links_at(events: pl.DataFrame, periods: pl.DataFrame, delistings: pl.DataFrame) -> pl.DataFrame:
    """Each Event's Links open at its moment, with the Target and its role.

    `events` holds `event_id`, `cik` (the Source) and `moment`; `periods` the Links' renewal
    periods (the `links` schema, computed without delisting ends); `delistings` the confirmed
    delistings.
    """
    sides = []
    for source, target, role in (("a_cik", "b_cik", "customer"), ("b_cik", "a_cik", "supplier")):
        supply = periods.filter(pl.col("link_type") == "supply", pl.col(target).is_not_null())
        sides.append(
            events.join(supply, left_on="cik", right_on=source).select(
                "event_id",
                pl.col("cik").alias("source_cik"),
                pl.col(target).alias("cik"),
                pl.lit(role).alias("role"),
                "link_id",
                "moment",
                "valid_from",
                "valid_to",
            )
        )
    competition = periods.filter(pl.col("link_type") == "competition")
    for source, target in (("a_cik", "b_cik"), ("b_cik", "a_cik")):
        sides.append(
            events.join(
                competition.filter(pl.col(target).is_not_null()), left_on="cik", right_on=source
            ).select(
                "event_id",
                pl.col("cik").alias("source_cik"),
                pl.col(target).alias("cik"),
                pl.lit("competitor").alias("role"),
                "link_id",
                "moment",
                "valid_from",
                "valid_to",
            )
        )
    open_then = (
        pl.concat(sides)
        .filter(pl.col("valid_from") <= pl.col("moment"), pl.col("valid_to") > pl.col("moment"))
        .with_row_index("_row")
    )
    ended = _ended_by(open_then, delistings, "source_cik") | _ended_by(open_then, delistings, "cik")
    return (
        open_then.filter(~ended)
        .drop("_row", "valid_from", "valid_to")
        .unique(["event_id", "cik", "role", "link_id"])
    )


def with_attributes(pairs: pl.DataFrame, evidence: pl.DataFrame) -> pl.DataFrame:
    """Each pair with its Link's attributes from each side's latest evidence known at its moment.

    `evidence` is the `link_evidence` table: one row per Link and report, by its discloser.
    """
    latest = (
        pairs.select("event_id", "cik", "source_cik", "link_id", "moment")
        .join(evidence.select("link_id", "discloser").unique(), on="link_id")
        .sort("moment")
        .join_asof(
            evidence.sort("accepted_at").drop("link_type", "a_cik", "b_cik"),
            left_on="moment",
            right_on="accepted_at",
            by=["link_id", "discloser"],
            strategy="backward",
            check_sortedness=False,
        )
        .filter(pl.col("accepted_at").is_not_null())
    )
    strongest = [
        pl.col(attribute)
        .replace_strict(levels, list(range(len(levels))), default=None)
        .max()
        .alias(f"_{attribute}")
        for attribute, levels in LEVELS.items()
    ]
    flows = pl.col("flow").sort_by("accepted_at", descending=True)
    attributes = latest.group_by("event_id", "cik", "link_id").agg(
        flows.first().alias("flow"),
        pl.col("revenue_share").max(),
        (pl.col("discloser") == pl.col("source_cik")).any().alias("disclosed_by_source"),
        (pl.col("discloser") == pl.col("cik")).any().alias("disclosed_by_target"),
        *strongest,
    )
    named = attributes.with_columns(
        pl.col(f"_{attribute}")
        .replace_strict(list(range(len(levels))), levels, default=None)
        .alias(attribute)
        for attribute, levels in LEVELS.items()
    ).drop([f"_{attribute}" for attribute in LEVELS])
    return pairs.join(named, on=["event_id", "cik", "link_id"], how="left")


def own_events(pairs: pl.DataFrame, windows: pl.DataFrame, events: pl.DataFrame) -> pl.Series:
    """Whether each pair's firm has an Event of its own overlapping the Source's Announcement
    window. `windows` holds each Event's `event_id`, `day0` and `window_end`; `events` every
    firm's Events (`cik`, `day0`, `window_end`)."""
    rows = pairs.select("event_id", "cik").with_row_index("_row").join(windows, on="event_id")
    overlapping = (
        rows.join(
            events.select(
                "cik", pl.col("day0").alias("own_day0"), pl.col("window_end").alias("own_end")
            ),
            on="cik",
        )
        .filter(pl.col("own_day0") <= pl.col("window_end"), pl.col("own_end") >= pl.col("day0"))
        .get_column("_row")
        .unique()
    )
    return pl.Series("own_event", range(pairs.height)).is_in(overlapping.implode())


def own_filings(pairs: pl.DataFrame, windows: pl.DataFrame, filed: pl.DataFrame) -> pl.Series:
    """Whether each pair's firm filed news the market could first react to inside the Source's
    Announcement window. `filed` holds each 8-K or 6-K's firm and first reacting session (`cik`,
    `reacting`)."""
    rows = pairs.select("event_id", "cik").with_row_index("_row").join(windows, on="event_id")
    inside = (
        rows.join(filed.select("cik", "reacting"), on="cik")
        .filter(pl.col("reacting").is_between(pl.col("day0"), pl.col("window_end")))
        .get_column("_row")
        .unique()
    )
    return pl.Series("own_filing", range(pairs.height)).is_in(inside.implode())


def own_headlines(pairs: pl.DataFrame, spans: pl.DataFrame, headlines: pl.DataFrame) -> pl.Series:
    """Whether a headline about each pair's firm was published inside the window's span, null
    where the span starts before the first headline. `spans` holds each Event's `after` (the
    close before its window) and `through` (its window's close); `headlines` (`cik`,
    `created_at`)."""
    first = headlines.get_column("created_at").min()
    rows = pairs.select("event_id", "cik").with_row_index("_row").join(spans, on="event_id")
    inside = (
        rows.join(headlines.select("cik", "created_at"), on="cik")
        .filter(pl.col("created_at") > pl.col("after"), pl.col("created_at") <= pl.col("through"))
        .get_column("_row")
        .unique()
    )
    found = pairs.select(pl.int_range(pl.len()).alias("_row")).join(
        rows.select("_row", "after"), on="_row", how="left"
    )
    return found.select(
        pl.when(pl.lit(first).is_null() | (pl.col("after") < pl.lit(first)))
        .then(None)
        .otherwise(pl.col("_row").is_in(inside.implode()))
        .alias("own_headline")
    ).to_series()


def control_candidates(
    linked: pl.DataFrame,
    eligible: pl.DataFrame,
    windows: pl.DataFrame,
    events: pl.DataFrame,
) -> pl.DataFrame:
    """Up to five ranked control firms for each linked pair.

    `linked` holds the linked pairs (`event_id`, `source_cik`, `cik`) with each Event's `day0`
    and the Target's `sic3` and `log_cap` before it; `eligible` the Universe firms on each Day 0
    priced at $5 or more before it (`day0`, `cik`, `sic3`, `log_cap`); `windows` each Event's
    Announcement window and `events` every firm's Events, to leave out firms with their own.
    """
    # Sizes fall in bins of the tolerance's width, so a candidate within it is in a neighbouring
    # bin and the join stays near each Target's size instead of spanning its industry.
    bin_of = (pl.col("log_cap") / CONTROL_TOLERANCE).floor().cast(pl.Int64)
    targets = (
        linked.select(
            "event_id", "source_cik", pl.col("cik").alias("matched_cik"), "day0", "sic3", "log_cap"
        )
        # A Target linked in two roles gets one set of candidates.
        .unique()
        .with_columns(pl.concat_list(bin_of - 1, bin_of, bin_of + 1).alias("bin"))
        .explode("bin")
    )
    pool = eligible.select(
        "day0",
        "sic3",
        pl.col("cik").alias("candidate"),
        pl.col("log_cap").alias("candidate_cap"),
        bin_of.alias("bin"),
    )
    linked_firms = linked.select("event_id", pl.col("cik").alias("candidate"))
    candidates = (
        targets.join(pool, on=["day0", "sic3", "bin"])
        .with_columns((pl.col("candidate_cap") - pl.col("log_cap")).abs().alias("size_distance"))
        .filter(
            pl.col("size_distance") <= CONTROL_TOLERANCE,
            pl.col("candidate") != pl.col("source_cik"),
            pl.col("candidate") != pl.col("matched_cik"),
        )
        .join(linked_firms, on=["event_id", "candidate"], how="anti")
        .rename({"candidate": "cik"})
    )
    candidates = candidates.filter(~own_events(candidates, windows, events))
    return (
        candidates.sort("event_id", "matched_cik", "size_distance", "cik")
        .with_columns(pl.int_range(pl.len()).over("event_id", "matched_cik").add(1).alias("rank"))
        .filter(pl.col("rank") <= CONTROL_CANDIDATES)
        .select(
            "event_id",
            "source_cik",
            "cik",
            pl.lit("control").alias("role"),
            "matched_cik",
            pl.col("rank").cast(pl.Int32),
            "size_distance",
        )
    )


def event_pairs(
    events: pl.DataFrame,
    periods: pl.DataFrame,
    delistings: pl.DataFrame,
    evidence: pl.DataFrame,
    universe: pl.DataFrame,
    every_event: pl.DataFrame,
    filed: pl.DataFrame,
    headlines: pl.DataFrame,
    sessions: pl.DataFrame,
) -> pl.DataFrame:
    """Every Event's linked pairs and its control firms' candidates.

    `events` holds the Events (`event_id`, `cik`, `first_accepted_at`, `day0`, `window_end`);
    `universe` the company panel (`session`, `cik`, `in_universe`, `sic`, `market_cap`,
    `close`); `every_event` every firm's Events (`cik`, `day0`, `window_end`); `filed` every
    firm's 8-Ks and 6-Ks with their first reacting session (`cik`, `reacting`); `headlines` the
    headlines about each firm (`cik`, `created_at`); `sessions` the calendar (`session`,
    `close_at`).
    """
    moments = events.select("event_id", "cik", pl.col("first_accepted_at").alias("moment"))
    windows = events.select("event_id", "day0", "window_end")
    linked = with_attributes(links_at(moments, periods, delistings), evidence)
    panel = (
        universe.sort("cik", "session")
        .with_columns(
            pl.col("close").shift(1).over("cik").alias("close_before"),
            pl.col("market_cap").shift(1).over("cik").alias("cap_before"),
        )
        .filter(pl.col("session").is_in(windows.get_column("day0").unique().implode()))
        .select(
            pl.col("session").alias("day0"),
            "cik",
            "in_universe",
            pl.col("sic").str.slice(0, 3).alias("sic3"),
            pl.col("cap_before").log().alias("log_cap"),
            "close_before",
        )
    )
    sized = linked.join(windows, on="event_id").join(
        panel.select("day0", "cik", "sic3", "log_cap"), on=["day0", "cik"], how="left"
    )
    eligible = panel.filter(
        pl.col("in_universe"),
        pl.col("close_before") >= MIN_PRICE,
        pl.col("log_cap").is_not_null(),
        pl.col("sic3").is_not_null(),
    )
    controls = control_candidates(
        sized.filter(pl.col("sic3").is_not_null(), pl.col("log_cap").is_not_null()),
        eligible,
        windows,
        every_event,
    )
    targets = sized.with_columns(own_events(sized, windows, every_event))
    rows = pl.concat(
        [targets, controls.with_columns(pl.lit(False).alias("own_event"))], how="diagonal_relaxed"
    )
    rows = rows.with_columns(
        own_filings(rows, windows, filed),
        own_headlines(rows, window_spans(windows, sessions), headlines),
    )
    return rows.select(PAIRS_SCHEMA.keys()).cast(pl.Schema(PAIRS_SCHEMA))


def window_spans(windows: pl.DataFrame, sessions: pl.DataFrame) -> pl.DataFrame:
    """Each Event's window as moments: from the close of the session before its Day 0 through
    the close of its last session (`event_id`, `after`, `through`)."""
    closes = sessions.sort("session").select(
        "session", "close_at", pl.col("close_at").shift(1).alias("before")
    )
    return (
        windows.join(closes.select(pl.col("session").alias("day0"), "before"), on="day0")
        .join(closes.select(pl.col("session").alias("window_end"), "close_at"), on="window_end")
        .select("event_id", pl.col("before").alias("after"), pl.col("close_at").alias("through"))
    )
