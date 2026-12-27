"""Do portfolio Impact ranges cover (H4c, spec 12)?

Every session of the walk-forward years from the second on, each synthetic portfolio gets one range
for the impact of the day's Events on it, from the Release-moment forecasts of the main forecaster,
and its realized impact. A holding with an Event of its own counts by its Source reaction, any other
by its Transfer; a Target that several Sources' Events reach on one day moves once, so its forecasts
are averaged. The errors resampled are those of earlier sessions in the same VIX tercile whose
outcomes are all known, a whole Day 0 date at a time, all of them out of sample; the first test
year provides the first ones.

- `portfolio_ranges`: each portfolio's range and impact on each session that reaches it.
- `portfolio_coverage`: each family's coverage, tested over its portfolios together with a session
  as the unit, and the share of its portfolios that Kupiec's and Christoffersen's joint test
  rejects at 5% on their own.
"""

import numpy as np
import polars as pl

from disprop import checks
from disprop.forecast.evaluation import coverage_test, session_coverage_test
from disprop.forecast.forecasters import FEATURES
from disprop.forecast.forecasts import Run
from disprop.forecast.portfolio import (
    KINDS,
    Affected,
    ErrorPool,
    impact_draws,
    synthetic_portfolios,
)
from disprop.forecast.tasks import PRIMARY, task_named
from disprop.forecast.walkforward import HOLDOUT, WALK_FORWARD, Period
from disprop.pipeline import Context, Read, Step
from disprop.preregistration import is_opened, require_frozen, require_opened

RELEASE_TASKS = (PRIMARY, task_named("release-source_reaction"))
RANGES = (0.8, 0.95)
DRAWS = 1_000
SEED = 20261227
# A tercile with fewer earlier sessions draws from all of them.
MIN_SESSIONS = 60

PORTFOLIO_RANGES_SCHEMA: dict[str, pl.DataType] = {
    "family": pl.String(),
    "portfolio": pl.Int32(),
    "session": pl.Date(),
    "ordinal": pl.Int64(),
    # Holdings the day's Events reach, and their share of the portfolio.
    "reached": pl.Int32(),
    "reached_weight": pl.Float64(),
    "expected": pl.Float64(),
    **{
        f"{end}_{round(coverage * 100)}": pl.Float64()
        for coverage in RANGES
        for end in ("lower", "upper")
    },
    "impact": pl.Float64(),
}
PORTFOLIO_COVERAGE_SCHEMA: dict[str, pl.DataType] = {
    "family": pl.String(),
    "nominal": pl.Float64(),
    "portfolios": pl.UInt32(),
    "ranges": pl.UInt32(),
    "sessions": pl.UInt32(),
    "coverage": pl.Float64(),
    "mean_width": pl.Float64(),
    "coverage_p": pl.Float64(),
    "independence_p": pl.Float64(),
    "conditional_p": pl.Float64(),
    # Portfolios with at least a hundred ranges whose own joint test rejects at 5%.
    "tested": pl.UInt32(),
    "rejected": pl.Float64(),
}
MIN_RANGES = 100


def firm_days(forecasts: pl.DataFrame) -> pl.DataFrame:
    """One row per firm and session from the Release forecasts: its kind, forecast median, half the
    width of its 80% range, its outcome, the session it resolved in and its standardized error."""
    kind = pl.when(pl.col("role") == "source").then(pl.lit("source")).otherwise(pl.lit("target"))
    return (
        forecasts.with_columns(kind.alias("kind"))
        .group_by("session", "ordinal", "vix_tercile", "cik", "kind")
        .agg(
            pl.col("q50").mean().alias("median"),
            ((pl.col("upper_80") - pl.col("lower_80")) / 2).mean().alias("half"),
            pl.col("outcome").mean(),
            pl.col("resolved").max(),
        )
        # A firm with its own Event is measured on that alone.
        .sort("ordinal", "cik", "kind")
        .unique(["ordinal", "cik"], keep="first", maintain_order=True)
        .filter(pl.col("half") > 0)
        .with_columns(((pl.col("outcome") - pl.col("median")) / pl.col("half")).alias("error"))
    )


def portfolio_ranges(days: pl.DataFrame, universe: pl.DataFrame, first_year: int) -> pl.DataFrame:
    """Every synthetic portfolio's range and impact on each session from `first_year` on.

    `days` are the `firm_days`; `universe` holds each year's Universe on its first session (`year`,
    `cik`, `market_cap`, `sector`), from which that year's portfolios are formed.
    """
    ordinals, position = np.unique(days.get_column("ordinal").to_numpy(), return_inverse=True)
    pool = ErrorPool.of(
        position,
        days.get_column("kind").replace_strict(list(KINDS), [0, 1]).to_numpy(),
        days.get_column("error").to_numpy(),
    )
    by_session = days.partition_by("ordinal", as_dict=True)
    tercile = np.array([by_session[(int(ordinal),)].item(0, "vix_tercile") for ordinal in ordinals])
    # A disclosure made after a close can react over two sessions, so a session's errors are known
    # once its last outcome is.
    resolved = np.array(
        [by_session[(int(ordinal),)].get_column("resolved").max() for ordinal in ordinals]
    )
    rows = []
    portfolios: dict[int, list] = {}
    for index, ordinal in enumerate(ordinals):
        today = by_session[(int(ordinal),)]
        session = today.item(0, "session")
        if session.year < first_year:
            continue
        if session.year not in portfolios:
            firms = universe.filter(pl.col("year") == session.year)
            portfolios[session.year] = (
                synthetic_portfolios(firms, SEED + session.year) if firms.height else []
            )
        earlier = np.flatnonzero(resolved < ordinal)
        alike = earlier[tercile[earlier] == tercile[index]]
        candidates = alike if len(alike) >= MIN_SESSIONS else earlier
        generator = np.random.default_rng([SEED, int(ordinal)])
        chosen = candidates[generator.integers(len(candidates), size=DRAWS)]
        place = {cik: row for row, cik in enumerate(today.get_column("cik").to_list())}
        medians, halves, outcomes = (
            today.get_column(name).to_numpy() for name in ("median", "half", "outcome")
        )
        kinds = today.get_column("kind").replace_strict(list(KINDS), [0, 1]).to_numpy()
        for number, portfolio in enumerate(portfolios[session.year]):
            held = [
                (place[cik], weight)
                for cik, weight in zip(portfolio.ciks, portfolio.weights, strict=True)
                if cik in place
            ]
            if not held:
                continue
            at = np.array([row for row, _ in held])
            weights = np.array([weight for _, weight in held])
            reached = Affected(weights, medians[at], halves[at], kinds[at])
            draws = impact_draws(reached, pool, chosen, generator)
            ends = {
                f"{end}_{round(coverage * 100)}": float(np.quantile(draws, level))
                for coverage in RANGES
                for end, level in (
                    ("lower", (1 - coverage) / 2),
                    ("upper", (1 + coverage) / 2),
                )
            }
            rows.append(
                {
                    "family": portfolio.family,
                    "portfolio": number,
                    "session": session,
                    "ordinal": int(ordinal),
                    "reached": len(held),
                    "reached_weight": float(weights.sum()),
                    "expected": float(np.median(draws)),
                    **ends,
                    "impact": float(weights @ outcomes[at]),
                }
            )
    return pl.DataFrame(rows, schema=PORTFOLIO_RANGES_SCHEMA)


def portfolio_coverage(ranges: pl.DataFrame) -> pl.DataFrame:
    """Each family's coverage at each level, with its tests."""
    rows = []
    for (family,), group in ranges.group_by("family", maintain_order=True):
        for nominal in RANGES:
            percent = round(nominal * 100)
            lower, upper = pl.col(f"lower_{percent}"), pl.col(f"upper_{percent}")
            covered = group.sort("ordinal").with_columns(
                pl.col("impact").is_between(lower, upper).alias("covered"),
                (upper - lower).alias("width"),
            )
            hits, sessions = (
                covered.get_column(name).to_numpy() for name in ("covered", "ordinal")
            )
            joint = session_coverage_test(hits, sessions, nominal)
            # A portfolio is formed anew each year, so a year's portfolio stands for itself.
            own = [
                coverage_test(one.get_column("covered").to_numpy(), nominal).conditional_p
                for _, one in covered.group_by(
                    "portfolio", pl.col("session").dt.year(), maintain_order=True
                )
                if one.height >= MIN_RANGES
            ]
            rows.append(
                {
                    "family": family,
                    "nominal": nominal,
                    "portfolios": covered.select(
                        pl.struct("portfolio", pl.col("session").dt.year()).n_unique()
                    ).item(),
                    "ranges": covered.height,
                    "sessions": len(np.unique(sessions)),
                    "coverage": joint.coverage,
                    "mean_width": covered.get_column("width").mean(),
                    "coverage_p": joint.coverage_p,
                    "independence_p": joint.independence_p,
                    "conditional_p": joint.conditional_p,
                    "tested": len(own),
                    "rejected": float(np.mean(np.array(own) < 0.05)) if own else None,
                }
            )
    return pl.DataFrame(rows, schema=PORTFOLIO_COVERAGE_SCHEMA)


def _spans() -> tuple[str, ...]:
    return ("walk_forward", HOLDOUT.name) if is_opened() else ("walk_forward",)


def span_partition(corpus: str, span: str) -> str:
    return f"{corpus}-{span}"


def _periods(span: str) -> tuple[Period, ...]:
    return (*WALK_FORWARD, HOLDOUT) if span == HOLDOUT.name else WALK_FORWARD


def _forecast_runs(partition: str) -> list[str]:
    corpus, span = partition.split("-")
    return [
        Run(corpus, task, period, FEATURES).partition
        for task in RELEASE_TASKS
        for period in _periods(span)
    ]


def _portfolio_ranges(context: Context, partition: str) -> pl.DataFrame:
    require_frozen()
    span = partition.split("-")[1]
    if span == HOLDOUT.name:
        require_opened()
    tables = context.tables
    days = firm_days(tables.read("forecasts", _forecast_runs(partition)))
    if days.is_empty():
        return pl.DataFrame(schema=PORTFOLIO_RANGES_SCHEMA)
    panel = tables.read("universe", columns=("session", "cik", "in_universe", "market_cap")).filter(
        "in_universe"
    )
    opening = panel.group_by(pl.col("session").dt.year().alias("year")).agg(pl.col("session").min())
    sectors = tables.read("company_features", columns=("session", "cik", "sector"))
    universe = panel.join(opening, on="session").join(sectors, on=["session", "cik"], how="left")
    # The holdout's first errors come from the walk-forward years, the others' from the first one.
    first = HOLDOUT.start.year if span == HOLDOUT.name else WALK_FORWARD[1].start.year
    ranges = portfolio_ranges(days, universe, first)
    return ranges.filter(pl.col("session") >= HOLDOUT.start) if span == HOLDOUT.name else ranges


def _portfolio_coverage(context: Context, partition: str) -> pl.DataFrame:
    return portfolio_coverage(context.tables.read("portfolio_ranges", [partition]))


def _partitions(context: Context) -> list[str]:
    return [span_partition(context.settings.corpus, span) for span in _spans()]


def _range_reads(_: Context, partition: str) -> dict[str, Read]:
    return {"forecasts": _forecast_runs(partition)}


PORTFOLIO_RANGES = Step(
    name="portfolio_ranges",
    version="2",
    compute=_portfolio_ranges,
    partitions=_partitions,
    inputs=("forecasts", "universe", "company_features"),
    reads=_range_reads,
    checks=(
        checks.schema(PORTFOLIO_RANGES_SCHEMA),
        checks.not_null(*PORTFOLIO_RANGES_SCHEMA),
        checks.unique("family", "portfolio", "session"),
    ),
)
PORTFOLIO_COVERAGE = Step(
    name="portfolio_coverage",
    version="1",
    compute=_portfolio_coverage,
    partitions=_partitions,
    inputs=("portfolio_ranges",),
    reads=lambda _, partition: {"portfolio_ranges": [partition]},
    checks=(checks.schema(PORTFOLIO_COVERAGE_SCHEMA), checks.unique("family", "nominal")),
)

STEPS = (PORTFOLIO_RANGES, PORTFOLIO_COVERAGE)
