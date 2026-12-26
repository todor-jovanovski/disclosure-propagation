"""Features of every Event's linked pairs, as known at the Event (spec 11.2): the Target's own
state, the Link between the two firms, and how the baseline networks connect them.

Each row is one Source Event and one Target in one role, as `event_pairs` holds them, so a firm
linked to the Source in two roles has a row, and later a forecast, for each. The Target's state
comes from its latest company features known strictly before the Event's cutoff, the same rule as
the Source's (`features`), and the Link's from the evidence filed by the Event's first acceptance,
at which its Targets are decided (spec 10).

- The Target: size, risk, liquidity and sector; its open Links with other Listed firms; and the
  largest share of revenue its latest annual report attributes to one unnamed customer (zero when
  the report names none, null when no report of it was read).
- The Link: its attributes, which sides disclose it, how many reports have stated it and how long
  ago the first did; and how many of the Event's Shock statements name the Target, for the
  statements known at the Release moment and for all of them.
- The baseline connections: the same SIC three-digit code, the two firms' trailing return
  correlation and whether the Target is among the Source's top partners by it, and whether the two
  were product-similarity peers in the latest month closed.

No row reads a return from the Event's Day 0 on.
"""

import polars as pl

from disprop import checks
from disprop.baseline_networks import pair_correlations
from disprop.forecast.features import latest_known
from disprop.forecast.tasks import TARGET_ROLES
from disprop.pairs import confirmed_delistings
from disprop.pipeline import Context, Read, Step
from disprop.product_similarity import PRODUCT_PEERS_SCHEMA, peers_at
from disprop.steps.links import UNNAMED_SCHEMA
from disprop.steps.network import renewal_periods

# The Target's company features a pair carries, as `target_<name>`.
COMPANY_COLUMNS: dict[str, pl.DataType] = {
    "log_market_cap": pl.Float64(),
    "size_group": pl.Int8(),
    "sector": pl.String(),
    "beta": pl.Float64(),
    "total_vol_60": pl.Float64(),
    "idiosyncratic_vol_60": pl.Float64(),
    "amihud_60": pl.Float64(),
    "log_dollar_volume_60": pl.Float64(),
}
# The Link's attributes, as `event_pairs` found them known at the Event.
LINK_COLUMNS: dict[str, pl.DataType] = {
    "flow": pl.String(),
    "revenue_share": pl.Float64(),
    "supplier_dependency": pl.String(),
    "customer_dependency": pl.String(),
    "specificity": pl.String(),
    "prominence": pl.String(),
    "disclosed_by_source": pl.Boolean(),
    "disclosed_by_target": pl.Boolean(),
}

MENTION_COLUMNS = (
    "event_id",
    "first_accepted_at",
    "accession",
    "accepted_at",
    "statement",
    "counterparties",
)
PEER_COLUMNS = ("as_of", "cik", "peer", "similarity")

PAIR_FEATURES_SCHEMA: dict[str, pl.DataType] = {
    "event_id": pl.String(),
    "source_cik": pl.Int64(),
    "cik": pl.Int64(),
    "role": pl.String(),
    # The Event's first acceptance, and the latest Knowledge time among the features.
    "moment": pl.Datetime("us", "UTC"),
    "known_at": pl.Datetime("us", "UTC"),
    # A Target with an Event of its own overlapping the Source's Announcement window.
    "own_event": pl.Boolean(),
    **{f"target_{name}": dtype for name, dtype in COMPANY_COLUMNS.items()},
    "target_links": pl.Int32(),
    # In percent of revenue.
    "target_unnamed_share": pl.Float64(),
    **LINK_COLUMNS,
    "link_reports": pl.Int32(),
    "link_age_days": pl.Float64(),
    "mentions_at_release": pl.Int32(),
    "mentions": pl.Int32(),
    "same_sic3": pl.Boolean(),
    "return_correlation": pl.Float64(),
    "correlation_partner": pl.Boolean(),
    "product_peer": pl.Boolean(),
    "product_similarity": pl.Float64(),
}


def open_link_counts(
    firms: pl.DataFrame, periods: pl.DataFrame, delistings: pl.DataFrame
) -> pl.Series:
    """How many Links with other Listed firms each `cik` of `firms` had open at its `moment`.

    `periods` holds the Links' renewal periods and `delistings` the confirmed delistings, which end
    a firm's Links once confirmed, as `disprop.pairs` reads them.
    """
    confirmed = delistings.group_by("cik").agg(pl.col("confirmed_at").min())
    ends = periods.filter(pl.col("a_cik").is_not_null(), pl.col("b_cik").is_not_null())
    for side in ("a_cik", "b_cik"):
        ends = ends.join(
            confirmed.rename({"cik": side, "confirmed_at": f"{side}_end"}), on=side, how="left"
        )
    ends = ends.with_columns(
        pl.min_horizontal("valid_to", "a_cik_end", "b_cik_end").alias("end_at")
    ).filter(pl.col("end_at") > pl.col("valid_from"))
    changes = pl.concat(
        [
            ends.select(pl.col(side).alias("cik"), pl.col(at).alias("at"), pl.lit(step).alias("by"))
            for side in ("a_cik", "b_cik")
            for at, step in (("valid_from", 1), ("end_at", -1))
        ]
    )
    counts = (
        changes.group_by("cik", "at")
        .agg(pl.col("by").sum())
        .sort("cik", "at")
        .with_columns(pl.col("by").cum_sum().over("cik").alias("open"))
        .sort("at")
    )
    return (
        firms.select("cik", "moment")
        .with_row_index("_row")
        .sort("moment")
        .join_asof(
            counts.select("cik", "at", "open"),
            left_on="moment",
            right_on="at",
            by="cik",
            strategy="backward",
            check_sortedness=False,
        )
        .sort("_row")
        .select(pl.col("open").fill_null(0).cast(pl.Int32).alias("target_links"))
        .to_series()
    )


def evidence_history(evidence: pl.DataFrame) -> pl.DataFrame:
    """After each report that states a Link: how many had stated it by then, and the first one's
    acceptance (`link_id`, `evidence_at`, `link_reports`, `first_at`)."""
    ordered = evidence.select("link_id", "accepted_at").sort("link_id", "accepted_at")
    return ordered.select(
        "link_id",
        pl.col("accepted_at").alias("evidence_at"),
        pl.int_range(1, pl.len() + 1).over("link_id").cast(pl.Int32).alias("link_reports"),
        pl.col("accepted_at").first().over("link_id").alias("first_at"),
    ).sort("evidence_at")


def unnamed_shares(reports: pl.DataFrame, dependencies: pl.DataFrame) -> pl.DataFrame:
    """Each annual report's largest share of revenue from one unnamed customer (`cik`,
    `reported_at`, `target_unnamed_share`), zero when it states none.

    `reports` holds the reports read (`cik`, `accession`, `accepted_at`), `dependencies` their
    Unnamed dependencies.
    """
    largest = (
        dependencies.filter(
            pl.col("quote_verified"),
            pl.col("role") == "customer",
            pl.col("share_of") == "revenue",
        )
        .group_by("accession")
        .agg(pl.col("share").max().alias("target_unnamed_share"))
    )
    return (
        reports.join(largest, on="accession", how="left")
        .select(
            "cik",
            pl.col("accepted_at").alias("reported_at"),
            pl.col("target_unnamed_share").fill_null(0.0),
        )
        .sort("reported_at")
    )


def target_mentions(cards: pl.DataFrame) -> pl.DataFrame:
    """How many of an Event's Shock statements name each company, those known at the Release moment
    apart (`event_id`, `cik`, `mentions_at_release`, `mentions`)."""
    named = (
        cards.select(MENTION_COLUMNS)
        .explode("counterparties", empty_as_null=False, keep_nulls=False)
        .with_columns(pl.col("counterparties").struct.field("cik"))
        .filter(pl.col("cik").is_not_null())
        .unique(["event_id", "accession", "statement", "cik"])
    )
    return named.group_by("event_id", "cik").agg(
        (pl.col("accepted_at") <= pl.col("first_accepted_at"))
        .sum()
        .cast(pl.Int32)
        .alias("mentions_at_release"),
        pl.len().cast(pl.Int32).alias("mentions"),
    )


def pair_features(
    pairs: pl.DataFrame,
    events: pl.DataFrame,
    company: pl.DataFrame,
    links: tuple[pl.DataFrame, pl.DataFrame],
    delistings: pl.DataFrame,
    shares: pl.DataFrame,
    mentions: pl.DataFrame,
    returns: pl.DataFrame,
    peers: pl.DataFrame,
    calendar: pl.DataFrame,
) -> pl.DataFrame:
    """The features of each linked pair of `pairs` (the `event_pairs` schema).

    `events` holds each Event's `event_id`, `day0`, `moment` (its first acceptance) and `cutoff`;
    `company` the company features with each session's `sic3`; `links` the Link evidence and the
    Links' renewal periods; `shares` and `mentions` as the functions above give them; `returns` the
    Universe's daily returns; `peers` the product-similarity peers; and `calendar` the sessions.
    """
    evidence, periods = links
    rows = (
        pairs.filter(pl.col("role").is_in(TARGET_ROLES))
        .select("event_id", "source_cik", "cik", "role", "link_id", "own_event", *LINK_COLUMNS)
        .join(events, on="event_id")
    )
    source = company.select(
        pl.col("cik").alias("source_cik"), "known_at", pl.col("sic3").alias("source_sic3")
    )
    target = company.select(
        "cik",
        "known_at",
        "sic3",
        *(pl.col(name).alias(f"target_{name}") for name in COMPANY_COLUMNS),
    )
    rows = latest_known(rows, source, "cutoff", ["source_cik"], "source")
    rows = latest_known(rows, target, "cutoff", ["cik"], "target")
    rows = latest_known(
        rows, shares.rename({"reported_at": "known_at"}), "cutoff", ["cik"], "report"
    )
    rows = (
        rows.sort("moment")
        .join_asof(
            evidence_history(evidence),
            left_on="moment",
            right_on="evidence_at",
            by="link_id",
            strategy="backward",
            check_sortedness=False,
        )
        .join(mentions, on=["event_id", "cik"], how="left")
    )
    rows = rows.with_columns(open_link_counts(rows, periods, delistings))
    rows = pair_correlations(returns, rows, calendar)
    rows = _product_peers(rows, peers)
    return (
        rows.with_columns(
            pl.max_horizontal(
                "known_at_source", "known_at_target", "known_at_report", "evidence_at"
            ).alias("known_at"),
            ((pl.col("moment") - pl.col("first_at")).dt.total_seconds() / 86_400).alias(
                "link_age_days"
            ),
            pl.col("mentions_at_release", "mentions").fill_null(0),
            (pl.col("sic3") == pl.col("source_sic3")).alias("same_sic3"),
        )
        .select(PAIR_FEATURES_SCHEMA.keys())
        .cast(pl.Schema(PAIR_FEATURES_SCHEMA))
        .sort("event_id", "cik", "role")
    )


def _product_peers(rows: pl.DataFrame, peers: pl.DataFrame) -> pl.DataFrame:
    """Each pair with `product_peer` and `product_similarity`, null before the first network."""
    found = peers_at(
        peers,
        rows.select("cik", pl.col("source_cik").alias("peer"), pl.col("cutoff").alias("moment")),
    )
    return rows.with_columns(
        found.select(
            pl.when(pl.col("as_of").is_not_null()).then(pl.col("product_peer")),
            pl.col("similarity").alias("product_similarity"),
        )
    )


def _network_partitions(context: Context, corpus: str) -> list[str]:
    """The corpus's product-similarity networks, one partition a year."""
    return [
        partition
        for partition in context.tables.partitions("product_similarity")
        if partition.startswith(f"{corpus}-")
    ]


def _reads(context: Context, corpus: str) -> dict[str, Read]:
    return {
        "events": [corpus],
        "event_pairs": [corpus],
        "event_features": [corpus],
        "shock_cards": [corpus],
        "product_similarity": _network_partitions(context, corpus),
    }


def _company(context: Context, firms: pl.Series) -> pl.DataFrame:
    """The company features of some firms with the SIC three-digit code known at each session."""
    tables, ciks = context.tables, firms.implode()
    codes = pl.scan_parquet(tables.glob("universe")).filter(
        pl.col("cik").is_in(ciks), pl.col("in_universe"), ~pl.col("sic_backfilled")
    )
    return (
        pl.scan_parquet(tables.glob("company_features"))
        .filter(pl.col("cik").is_in(ciks))
        .select("cik", "session", "known_at", *COMPANY_COLUMNS)
        .join(
            codes.select("cik", "session", pl.col("sic").str.slice(0, 3).alias("sic3")),
            on=["cik", "session"],
            how="left",
        )
        .drop("session")
        .collect()
    )


def _pair_features(context: Context, corpus: str) -> pl.DataFrame:
    tables = context.tables
    links = renewal_periods(tables)
    pairs = tables.read("event_pairs", [corpus]).filter(pl.col("role").is_in(TARGET_ROLES))
    if links is None or pairs.is_empty():
        return pl.DataFrame(schema=PAIR_FEATURES_SCHEMA)
    events = tables.read("events", [corpus], ["event_id", "day0", "first_accepted_at"]).rename(
        {"first_accepted_at": "moment"}
    )
    cutoffs = tables.read("event_features", [corpus], ["event_id", "cutoff"])
    ciks = pl.concat([pairs.get_column("source_cik"), pairs.get_column("cik")]).unique()
    read = tables.partitions("unnamed_dependencies")
    reports = (
        tables.read("annual_reports")
        .filter(pl.col("accession").is_in(pl.Series(read, dtype=pl.String).implode()))
        .select("cik", "accession", "accepted_at")
        .unique()
    )
    dependencies = (
        tables.read("unnamed_dependencies") if read else pl.DataFrame(schema=UNNAMED_SCHEMA)
    )
    networks = _network_partitions(context, corpus)
    peers = (
        tables.read("product_similarity", networks, PEER_COLUMNS)
        if networks
        else pl.DataFrame(schema=PRODUCT_PEERS_SCHEMA)
    )
    returns = (
        pl.scan_parquet(tables.glob("universe"))
        .filter(pl.col("in_universe"))
        .select("cik", "session", "ret")
        .collect()
    )
    return pair_features(
        pairs,
        events.join(cutoffs, on="event_id"),
        _company(context, ciks),
        links,
        confirmed_delistings(tables.read("filings", columns=("cik", "form", "accepted_at"))),
        unnamed_shares(reports, dependencies),
        target_mentions(tables.read("shock_cards", [corpus], MENTION_COLUMNS)),
        returns,
        peers,
        tables.read("sessions"),
    )


PAIR_FEATURES = Step(
    name="pair_features",
    version="1",
    compute=_pair_features,
    partitions=lambda context: [context.settings.corpus],
    inputs=(
        "events",
        "event_pairs",
        "event_features",
        "company_features",
        "universe",
        "link_evidence",
        "resolved_link_records",
        "annual_reports",
        "filings",
        "unnamed_dependencies",
        "shock_cards",
        "product_similarity",
        "sessions",
    ),
    reads=_reads,
    checks=(
        checks.schema(PAIR_FEATURES_SCHEMA),
        checks.not_null("event_id", "source_cik", "cik", "role", "own_event", "target_links"),
        checks.unique("event_id", "cik", "role"),
        checks.known_by("known_at", "moment"),
        checks.in_range("link_age_days", 0.0),
        checks.in_range("return_correlation", -1.0001, 1.0001),
    ),
)

STEPS = (PAIR_FEATURES,)
