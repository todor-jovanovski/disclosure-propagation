"""Fundamental co-movement (H1, spec 9.2): a Supplier's revenue growth against its Customer's.

Each company's quarterly revenue comes from its XBRL facts as the surprise measures read their
history: the concept chosen over the twelve quarters through the quarter (the one reporting most
of them, joined by any that agrees with it to 0.1% wherever both report one), a fourth quarter
derived from its year less the first nine months where untagged. Growth is the year-over-year log
change, and each fiscal quarter counts in the calendar quarter its period ends in.

The unit is a calendar quarter and a Supply link open at its end as known then, the Supplier
against its Customer, with Control pairs: the Supplier's SIC three-digit peers on the quarter's
last session, unlinked to the Customer, nearest in log market capitalization within 0.5, against
the same Customer. Five are ranked, and the first three with growth in the quarter serve. Pairs
read no revenue, so they are built as soon as Links exist; joining growth to them is H1's test,
which waits for the Pre-registration tag like every outcome (ADR-0015).

The regression is the Explanatory track's: the supplier-side firm's growth on the Customer's,
alone and interacted with the linked indicator and with the Supplier's Dependency on the Customer,
with the supplier-side firm's industry by quarter absorbed and errors clustered by quarter and by
supplier-side firm; H1 predicts both interactions positive. Revenue growth has long tails (a
milestone payment, a first product's sales), so both growth variables are winsorized at their 1st
and 99th percentiles in the panel.
"""

import calendar
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta

import numpy as np
import polars as pl

from disprop.explanatory import Fit, fe_ols, one_sided_p
from disprop.figures import Fact
from disprop.pairs import CONTROL_CANDIDATES, CONTROL_TOLERANCE, CONTROLS, links_at, with_attributes
from disprop.sources.edgar import EASTERN
from disprop.surprises import REVENUE_CONCEPTS, History, quarter_index

# A quarter's index (`quarter_index`) is in months, so a year earlier is 12 less.
YEAR = 12

REVENUE_GROWTH_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    # The last day of the calendar quarter the fiscal quarter ends in.
    "quarter": pl.Date(),
    "revenue": pl.Float64(),
    "year_ago": pl.Float64(),
    # log(revenue / year_ago).
    "growth": pl.Float64(),
    "currency": pl.String(),
    "concept": pl.String(),
    # xbrl or derived, for the quarter and for its year-ago quarter.
    "source": pl.String(),
    "year_ago_source": pl.String(),
    # When the later of the two values was filed: the row's Knowledge time.
    "filed": pl.Date(),
}

H1_PAIRS_SCHEMA: dict[str, pl.DataType] = {
    "quarter": pl.Date(),
    # The supplier-side firm: the Supplier of a Supply link, or a control firm.
    "cik": pl.Int64(),
    "customer_cik": pl.Int64(),
    # supplier or control.
    "role": pl.String(),
    "link_id": pl.String(),
    # A control firm's Supplier, and its rank among the candidates (1 is the nearest).
    "matched_cik": pl.Int64(),
    "rank": pl.Int32(),
    "size_distance": pl.Float64(),
    # The supplier-side firm's industry on the quarter's last session, which the regression
    # absorbs by quarter.
    "sic3": pl.String(),
    # The Supplier's Dependency on the Customer, the strongest of both sides' latest evidence.
    "revenue_share": pl.Float64(),
    "supplier_dependency": pl.String(),
    "disclosed_by_supplier": pl.Boolean(),
    "disclosed_by_customer": pl.Boolean(),
}

H1_PANEL_SCHEMA: dict[str, pl.DataType] = {
    **H1_PAIRS_SCHEMA,
    "growth": pl.Float64(),
    "customer_growth": pl.Float64(),
}

# The regression's terms, in order; the two interactions carry H1's predictions.
H1_TERMS = (
    "customer_growth",
    "linked",
    "customer_growth_x_linked",
    "dependency",
    "customer_growth_x_dependency",
)
H1_PREDICTED = ("customer_growth_x_linked", "customer_growth_x_dependency")
# The share of each tail of a growth variable that winsorizing pulls in.
WINSORIZED = 0.01


def calendar_quarter(index: int) -> date:
    """The last day of the calendar quarter a fiscal quarter of this `quarter_index` ends in.

    The index counts the month after the one the period ends in, as 52- and 53-week quarters end
    within days of a month's end.
    """
    months = index - 2
    year, month = months // 12, months % 12 + 1
    last_month = (month - 1) // 3 * 3 + 3
    return date(year, last_month, calendar.monthrange(year, last_month)[1])


def company_growth(cik: int, facts: Sequence[Fact]) -> list[dict[str, object]]:
    """A company's revenue growth in each quarter that it and its year-ago quarter are known.

    Revenue is read in the currency most of the company's revenue facts are in, from the history
    of each quarter, as the surprise measures read it.
    """
    revenue = [fact for fact in facts if fact.concept in REVENUE_CONCEPTS]
    if not revenue:
        return []
    units = Counter(fact.unit for fact in revenue)
    currency = max(sorted(units), key=units.__getitem__)
    indices = sorted({quarter_index(fact.period_end) for fact in revenue if fact.unit == currency})
    latest = max(fact.filed for fact in revenue)
    by_quarter: dict[date, dict[str, object]] = {}
    for index in indices:
        # The quarter after it, so that its history holds it and the eleven before.
        history = History("revenue", currency, revenue, [], [], latest, index + 3)
        now, before = history.quarter(index), history.quarter(index - YEAR)
        if now is None or before is None or now.value <= 0 or before.value <= 0:
            continue
        # A change of fiscal year can put two fiscal quarters in one calendar quarter; the later
        # one counts.
        by_quarter[calendar_quarter(index)] = {
            "cik": cik,
            "quarter": calendar_quarter(index),
            "revenue": now.value,
            "year_ago": before.value,
            "growth": math.log(now.value / before.value),
            "currency": currency,
            "concept": history.concepts[0] if history.concepts else None,
            "source": now.source,
            "year_ago_source": before.source,
            "filed": max(now.filed, before.filed),
        }
    return list(by_quarter.values())


def revenue_growth(facts: pl.DataFrame) -> pl.DataFrame:
    """Every company's quarterly revenue growth from its XBRL facts (the `xbrl_facts` columns)."""
    rows: list[dict[str, object]] = []
    revenue = facts.filter(pl.col("concept").is_in(REVENUE_CONCEPTS)).sort("cik")
    for (cik,), group in revenue.group_by("cik", maintain_order=True):
        company = [
            Fact(
                concept=row["concept"],
                unit=row["unit"],
                period_start=row["period_start"],
                period_end=row["period_end"],
                value=row["value"],
                accession=row["accession"],
                filed=row["filed"],
            )
            for row in group.iter_rows(named=True)
        ]
        rows.extend(company_growth(int(cik), company))
    return pl.DataFrame(rows, schema=REVENUE_GROWTH_SCHEMA).sort("cik", "quarter")


def quarter_ends(first: date, last: date) -> list[date]:
    """The last days of the calendar quarters from the one holding `first` through `last`."""
    ends: list[date] = []
    year, quarter = first.year, (first.month - 1) // 3 + 1
    while True:
        month = quarter * 3
        end = date(year, month, calendar.monthrange(year, month)[1])
        if end > last:
            return ends
        ends.append(end)
        year, quarter = (year + 1, 1) if quarter == 4 else (year, quarter + 1)


def quarter_moment(quarter: date) -> datetime:
    """The end of a quarter's last day in Eastern time: what was known when the quarter closed."""
    closed = datetime.combine(quarter + timedelta(days=1), time(), tzinfo=EASTERN)
    return closed.astimezone(UTC) - timedelta(microseconds=1)


def open_links(
    quarters: Sequence[date], periods: pl.DataFrame, delistings: pl.DataFrame
) -> pl.DataFrame:
    """Every Link open at each quarter's end as known then, from each of its firms' side: the
    quarter, the firm (`source_cik`), its counterparty (`cik`) and the counterparty's `role`."""
    firms = (
        pl.concat([periods.get_column("a_cik"), periods.get_column("b_cik")]).drop_nulls().unique()
    )
    moments = pl.DataFrame(
        {
            "event_id": [quarter.isoformat() for quarter in quarters],
            "moment": [quarter_moment(quarter) for quarter in quarters],
        },
        schema={"event_id": pl.String(), "moment": pl.Datetime("us", "UTC")},
    )
    events = moments.join(pl.DataFrame({"cik": firms}, schema={"cik": pl.Int64()}), how="cross")
    return links_at(events, periods, delistings).with_columns(
        pl.col("event_id").str.to_date().alias("quarter")
    )


def h1_control_candidates(
    linked: pl.DataFrame, eligible: pl.DataFrame, connected: pl.DataFrame
) -> pl.DataFrame:
    """Up to five ranked control firms for each Supplier and Customer pair of a quarter.

    `linked` holds the pairs (`quarter`, `cik` the Supplier, `customer_cik`) with the Supplier's
    `sic3` and `log_cap` on the quarter's last session; `eligible` the Universe firms then
    (`quarter`, `cik`, `sic3`, `log_cap`); `connected` every firm with a Link to each Customer
    then (`quarter`, `customer_cik`, `cik`).
    """
    # Sizes fall in bins of the tolerance's width, so the join stays near each Supplier's size.
    bin_of = (pl.col("log_cap") / CONTROL_TOLERANCE).floor().cast(pl.Int64)
    targets = (
        linked.select(
            "quarter", "customer_cik", pl.col("cik").alias("matched_cik"), "sic3", "log_cap"
        )
        .with_columns(pl.concat_list(bin_of - 1, bin_of, bin_of + 1).alias("bin"))
        .explode("bin")
    )
    pool = eligible.select(
        "quarter",
        "sic3",
        pl.col("cik").alias("candidate"),
        pl.col("log_cap").alias("candidate_cap"),
        bin_of.alias("bin"),
    )
    return (
        targets.join(pool, on=["quarter", "sic3", "bin"])
        .with_columns((pl.col("candidate_cap") - pl.col("log_cap")).abs().alias("size_distance"))
        .filter(
            pl.col("size_distance") <= CONTROL_TOLERANCE,
            pl.col("candidate") != pl.col("matched_cik"),
            pl.col("candidate") != pl.col("customer_cik"),
        )
        .join(
            connected.rename({"cik": "candidate"}),
            on=["quarter", "customer_cik", "candidate"],
            how="anti",
        )
        .rename({"candidate": "cik"})
        .sort("quarter", "customer_cik", "matched_cik", "size_distance", "cik")
        .with_columns(
            pl.int_range(pl.len())
            .over("quarter", "customer_cik", "matched_cik")
            .add(1)
            .cast(pl.Int32)
            .alias("rank")
        )
        .filter(pl.col("rank") <= CONTROL_CANDIDATES)
        .select(
            "quarter",
            "cik",
            "customer_cik",
            pl.lit("control").alias("role"),
            "matched_cik",
            "rank",
            "size_distance",
            "sic3",
        )
    )


def h1_pairs(
    quarters: Sequence[date],
    periods: pl.DataFrame,
    delistings: pl.DataFrame,
    evidence: pl.DataFrame,
    universe: pl.DataFrame,
) -> pl.DataFrame:
    """Each quarter's Supply links open at its end, with the Supplier's Dependency on the
    Customer, and each pair's ranked control candidates.

    `periods` are the Links' renewal periods, `delistings` the confirmed delistings, `evidence`
    the `link_evidence` table, and `universe` the company panel (`session`, `cik`, `in_universe`,
    `sic`, `market_cap`).
    """
    links = open_links(quarters, periods, delistings)
    supply = links.filter(pl.col("role") == "customer")
    attributed = with_attributes(supply, evidence).select(
        "quarter",
        pl.col("source_cik").alias("cik"),
        pl.col("cik").alias("customer_cik"),
        "link_id",
        "revenue_share",
        "supplier_dependency",
        pl.col("disclosed_by_source").alias("disclosed_by_supplier"),
        pl.col("disclosed_by_target").alias("disclosed_by_customer"),
    )
    sessions = universe.select("session").unique().sort("session")
    last_sessions = (
        pl.DataFrame({"quarter": list(quarters)}, schema={"quarter": pl.Date()})
        .sort("quarter")
        .join_asof(sessions, left_on="quarter", right_on="session", strategy="backward")
    )
    panel = universe.join(last_sessions, on="session").select(
        "quarter",
        "cik",
        "in_universe",
        pl.col("sic").str.slice(0, 3).alias("sic3"),
        pl.col("market_cap").log().alias("log_cap"),
    )
    sized = attributed.join(
        panel.select("quarter", "cik", "sic3", "log_cap"), on=["quarter", "cik"], how="left"
    )
    eligible = panel.filter(
        pl.col("in_universe"), pl.col("log_cap").is_not_null(), pl.col("sic3").is_not_null()
    )
    connected = links.select("quarter", pl.col("source_cik").alias("customer_cik"), "cik").unique()
    controls = h1_control_candidates(
        sized.filter(pl.col("sic3").is_not_null(), pl.col("log_cap").is_not_null()),
        eligible,
        connected,
    )
    rows = pl.concat(
        [sized.with_columns(pl.lit("supplier").alias("role")), controls], how="diagonal_relaxed"
    )
    return (
        rows.select(H1_PAIRS_SCHEMA.keys())
        .cast(pl.Schema(H1_PAIRS_SCHEMA))
        .sort("quarter", "customer_cik", "role", "cik")
    )


def h1_panel(pairs: pl.DataFrame, growth: pl.DataFrame) -> pl.DataFrame:
    """Each linked pair whose Supplier and Customer both have growth in the quarter, with the
    first three of its control candidates that have growth then."""
    firm = growth.select("cik", "quarter", "growth")
    customer = firm.rename({"cik": "customer_cik", "growth": "customer_growth"})
    measured = pairs.join(firm, on=["cik", "quarter"]).join(
        customer, on=["customer_cik", "quarter"]
    )
    linked = measured.filter(pl.col("role") == "supplier")
    controls = (
        measured.filter(pl.col("role") == "control")
        .join(
            linked.select("quarter", "customer_cik", pl.col("cik").alias("matched_cik")),
            on=["quarter", "customer_cik", "matched_cik"],
            how="semi",
        )
        .sort("rank")
        .group_by("quarter", "customer_cik", "matched_cik", maintain_order=True)
        .head(CONTROLS)
    )
    return (
        pl.concat([linked, controls.select(linked.columns)])
        .select(H1_PANEL_SCHEMA.keys())
        .sort("quarter", "customer_cik", "role", "cik")
    )


def dependency(panel: pl.DataFrame, scale: Mapping[str, float]) -> pl.Series:
    """The Supplier's Dependency on the Customer as a number: the revenue share in percent where
    stated, else its level on `scale`, the Pre-registration's ordinal mapping in the same unit;
    zero for control firms."""
    levels = pl.col("supplier_dependency").replace_strict(
        list(scale), list(scale.values()), default=None, return_dtype=pl.Float64
    )
    value = pl.coalesce("revenue_share", levels)
    return panel.select(
        pl.when(pl.col("role") == "supplier").then(value).otherwise(0.0).alias("dependency")
    ).to_series()


def winsorized(values: np.ndarray) -> np.ndarray:
    """Values clipped to their `WINSORIZED` and 1 - `WINSORIZED` quantiles."""
    low, high = np.quantile(values, [WINSORIZED, 1 - WINSORIZED])
    return np.clip(values, low, high)


def h1_fit(panel: pl.DataFrame, scale: Mapping[str, float]) -> tuple[Fit, dict[str, float]]:
    """H1's regression and the one-sided p-value of each predicted interaction.

    Rows of a linked pair whose Dependency the scale cannot place are left out, and so are rows
    without an industry.
    """
    frame = panel.with_columns(dependency(panel, scale)).filter(
        pl.col("dependency").is_not_null(), pl.col("sic3").is_not_null()
    )
    linked = (frame.get_column("role") == "supplier").cast(pl.Float64).to_numpy()
    customer_growth = winsorized(frame.get_column("customer_growth").to_numpy())
    level = frame.get_column("dependency").to_numpy()
    x = np.column_stack(
        [customer_growth, linked, customer_growth * linked, level, customer_growth * level]
    )
    groups = (
        frame.get_column("sic3") + "|" + frame.get_column("quarter").cast(pl.String)
    ).to_numpy()
    clusters = [
        frame.get_column("quarter").cast(pl.String).to_numpy(),
        frame.get_column("cik").to_numpy(),
    ]
    growth = winsorized(frame.get_column("growth").to_numpy())
    fit = fe_ols(growth, x, H1_TERMS, groups, clusters)
    return fit, {term: one_sided_p(fit, term, +1) for term in H1_PREDICTED}


def quarters_between(evidence: pl.DataFrame, sessions: Iterable[date]) -> list[date]:
    """The quarter ends from the first Link evidence through the last session."""
    first = evidence.get_column("accepted_at").min()
    last = max(sessions, default=None)
    if not isinstance(first, datetime) or last is None:
        return []
    return quarter_ends(first.astimezone(EASTERN).date(), last)
