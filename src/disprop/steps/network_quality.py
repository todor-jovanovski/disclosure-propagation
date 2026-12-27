"""RQ1's comparisons as pipeline steps (spec 9.2; `disprop.network_quality`).

`concentration_pairs` reads SEC's data alone; `network_quality` compares the extracted Links with
it and with the baseline networks. Neither reads a return after an Event, so both run before the
Pre-registration.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime

import polars as pl

from disprop import checks
from disprop.baseline_networks import pair_correlations
from disprop.entities import Resolver
from disprop.network_quality import (
    CONCENTRATION_PAIRS_SCHEMA,
    NETWORK_QUALITY_SCHEMA,
    concentration_pairs,
    coverage,
    tagged_customers,
)
from disprop.pairs import confirmed_delistings, links_at
from disprop.pipeline import Context, Step
from disprop.product_similarity import PRODUCT_PEERS_SCHEMA, peers_at
from disprop.steps.network import renewal_periods
from disprop.steps.resolution import build_resolver


def one_company(resolver: Resolver) -> Callable[[str, datetime], int | None]:
    """The one company a name means at a moment, by its own names, else by another alias but a
    first word or a ticker, which name others too ("Ford" is Forward Industries' ticker)."""
    known: dict[tuple[str, date], int | None] = {}

    def resolve(name: str, moment: datetime) -> int | None:
        key = (name, moment.date())
        if key not in known:
            found = [
                one
                for one in resolver.candidates(name, moment, fuzzy_limit=0)
                if one.kind not in ("first_word", "ticker")
            ]
            exact = [one for one in found if one.match == "exact"]
            chosen = exact or found
            known[key] = chosen[0].cik if len(chosen) == 1 else None
        return known[key]

    return resolve


def _concentration_pairs(context: Context, _: str) -> pl.DataFrame:
    resolver = build_resolver(context.tables.read("aliases"))
    return concentration_pairs(context.tables.read("concentration_facts"), one_company(resolver))


def _open_links(context: Context, periods: pl.DataFrame) -> pl.DataFrame:
    """The Links between Listed firms open at each year's end as known then, once each, with the
    first session after it as the day their connections are measured on."""
    tables = context.tables
    sessions = tables.read("sessions", columns=("session",)).get_column("session").sort()
    first, last = periods.get_column("valid_from").min(), sessions.max()
    if not isinstance(first, datetime) or not isinstance(last, date):
        return pl.DataFrame()
    firms = pl.concat([periods["a_cik"], periods["b_cik"]]).drop_nulls().unique()
    years = []
    for year in range(first.year, last.year):
        opening = next((day for day in sessions if day.year == year + 1), None)
        if opening is not None:
            moment = datetime(year + 1, 1, 1, tzinfo=UTC)
            years.append({"event_id": str(year), "moment": moment, "day0": opening})
    if not years:
        return pl.DataFrame()
    moments = pl.DataFrame(years).with_columns(pl.col("moment").cast(pl.Datetime("us", "UTC")))
    delistings = confirmed_delistings(
        tables.read("filings", columns=("cik", "form", "accepted_at"))
    )
    found = links_at(moments.join(pl.DataFrame({"cik": firms}), how="cross"), periods, delistings)
    return (
        found.filter(pl.col("role") != "supplier")
        .with_columns(
            pl.when(pl.col("role") == "customer")
            .then(pl.lit("supply"))
            .otherwise(pl.lit("competition"))
            .alias("link_type"),
            pl.col("event_id").cast(pl.Int32).alias("year"),
        )
        .unique(["event_id", "link_id"])
        .join(moments.select("event_id", "day0"), on="event_id")
    )


def _network_quality(context: Context, _: str) -> pl.DataFrame:
    tables = context.tables
    links = renewal_periods(tables)
    if links is None:
        return pl.DataFrame(schema=NETWORK_QUALITY_SCHEMA)
    evidence, periods = links
    rows = tagged_customers(
        tables.read("concentration_pairs"), evidence, tables.partitions("resolved_link_records")
    )
    held = _open_links(context, periods)
    if held.height:
        panel = tables.read("universe", columns=("session", "cik", "in_universe", "sic", "ret"))
        codes = panel.select(
            pl.col("session").alias("day0"), "cik", pl.col("sic").str.slice(0, 3).alias("sic3")
        )
        returns = panel.filter("in_universe").select("cik", "session", "ret")
        calendar = tables.read("sessions")
        # A pair counts as partners when either firm is among the other's.
        one = pair_correlations(returns, held, calendar)
        other = pair_correlations(
            returns, held.rename({"cik": "source_cik", "source_cik": "cik"}), calendar
        )
        peers = (
            tables.read("product_similarity", columns=("as_of", "cik", "peer", "similarity"))
            if tables.partitions("product_similarity")
            else pl.DataFrame(schema=PRODUCT_PEERS_SCHEMA)
        ).unique(["as_of", "cik", "peer"])
        similar = peers_at(
            peers,
            held.select("cik", pl.col("source_cik").alias("peer"), "moment"),
        )
        joined = (
            held.with_columns(
                (
                    one["correlation_partner"].fill_null(False)
                    | other["correlation_partner"].fill_null(False)
                ).alias("correlation_partner"),
                pl.when(similar["as_of"].is_not_null())
                .then(similar["product_peer"])
                .alias("product_peer"),
            )
            .join(codes, on=["day0", "cik"], how="left")
            .join(
                codes.rename({"cik": "source_cik", "sic3": "source_sic3"}),
                on=["day0", "source_cik"],
                how="left",
            )
            .with_columns((pl.col("sic3") == pl.col("source_sic3")).alias("same_sic3"))
        )
        rows += coverage(joined, _peer_share(tables))
    return pl.DataFrame(rows, schema=NETWORK_QUALITY_SCHEMA)


def _peer_share(tables) -> float | None:
    """The share of all pairs of firms that are peers, which each month's network is set to."""
    if not tables.partitions("product_similarity"):
        return None
    months = tables.read("product_similarity", columns=("as_of", "sic3_share")).unique()
    mean = months.get_column("sic3_share").mean()
    return float(mean) if isinstance(mean, float) else None


CONCENTRATION_PAIRS = Step(
    name="concentration_pairs",
    version="1",
    compute=_concentration_pairs,
    partitions=lambda _: ["all"],
    inputs=("concentration_facts", "aliases"),
    checks=(
        checks.schema(CONCENTRATION_PAIRS_SCHEMA),
        checks.not_null("cik", "customer_cik", "accession", "member"),
        checks.unique("accession", "member"),
        checks.in_range("revenue_share", 0.0, 100.0),
    ),
)
NETWORK_QUALITY = Step(
    name="network_quality",
    version="1",
    compute=_network_quality,
    partitions=lambda _: ["all"],
    inputs=(
        "concentration_pairs",
        "link_evidence",
        "resolved_link_records",
        "annual_reports",
        "filings",
        "universe",
        "product_similarity",
        "sessions",
    ),
    checks=(checks.schema(NETWORK_QUALITY_SCHEMA), checks.not_null("measure", "part", "count")),
)

STEPS = (CONCENTRATION_PAIRS, NETWORK_QUALITY)
