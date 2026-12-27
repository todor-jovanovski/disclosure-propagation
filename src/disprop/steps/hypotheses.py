"""The Explanatory track as pipeline steps (spec 10; `disprop.hypotheses`).

- `effective_spreads`: every security's spread by month, from prices alone.
- `explanatory_panel`: the Events' Targets and control firms with their outcomes. The span `main`
  holds the Events before the Final holdout; `holdout` holds all of them, once it is opened.
- `source_panel`: the Events with their Source's reaction and what is known of it.
- `hypothesis_tests`: every test of H2, H3 and, on the span `holdout`, HL.
- `placebo_tests`: the content tests on Rewired placebos, one partition a seed, and on
  Pseudo-Events.
- `drift_portfolios`: H3e's calendar-time portfolios.

All but the first join outcomes to Events, so they refuse to run before the Pre-registration tag.
"""

from collections.abc import Sequence

import polars as pl

from disprop import checks
from disprop.baseline_networks import pair_correlations
from disprop.drift_portfolios import (
    DRIFT_PORTFOLIOS_SCHEMA,
    EFFECTIVE_SPREADS_SCHEMA,
    drift_portfolios,
    effective_spreads,
)
from disprop.explanatory import pseudo_events, rewire
from disprop.forecast.content import GUIDANCE_COLUMNS, SURPRISE_COLUMNS, content_partition
from disprop.forecast.features import latest_known
from disprop.forecast.tasks import Moment
from disprop.hypotheses import (
    DRIFT,
    FIRM_CONTROLS,
    MAIN,
    PANEL_SCHEMA,
    ROBUSTNESS,
    SOURCE_SCHEMA,
    TESTS_SCHEMA,
    acquisitions,
    aligned_columns,
    measured_firms,
    moderated_tests,
    propagation_tests,
    shock_table,
    source_tests,
    with_outcomes,
)
from disprop.intensities import MAGNITUDE_WEIGHTS
from disprop.outcomes import outcomes
from disprop.pairs import confirmed_delistings, event_pairs
from disprop.pipeline import Context, Read, Step
from disprop.preregistration import (
    FINAL_HOLDOUT_START,
    is_opened,
    require_frozen,
    require_opened,
)
from disprop.product_similarity import PRODUCT_PEERS_SCHEMA, peers_at
from disprop.sign_matrix import ROLES
from disprop.steps.abnormal import benchmark_inputs
from disprop.steps.network import renewal_periods

MAIN_SPAN, HOLDOUT_SPAN = "main", "holdout"
REWIRED_SEEDS = range(1, 101)
PSEUDO = "pseudo"
PSEUDO_SEED = 20261220
CARD_COLUMNS = (
    "event_id",
    "accession",
    "statement",
    "channel",
    "control_subtype",
    "magnitude",
    "novelty",
    "counterparties",
)


def _parts(partition: str) -> tuple[str, str]:
    corpus, name = partition.split("-")
    return corpus, name


def _gate(span: str) -> None:
    require_frozen()
    if span == HOLDOUT_SPAN:
        require_opened()


def _effective_spreads(context: Context, _: str) -> pl.DataFrame:
    tables = context.tables
    securities = (
        tables.read("securities")
        .filter(pl.col("kind") == "equity")
        .select("security", "query_symbol", "query_asof", "first_session", "last_session")
        .unique()
    )
    bars = (
        pl.scan_parquet(tables.glob("daily_bars"))
        .join(
            securities.lazy(),
            left_on=["symbol", "asof"],
            right_on=["query_symbol", "query_asof"],
        )
        .filter(
            pl.col("session").is_between(pl.col("first_session"), pl.col("last_session")),
            pl.col("volume") > 0,
            pl.col("low") > 0,
        )
        .select("security", "session", "high", "low", "close")
        .collect()
    )
    return effective_spreads(bars)


def _events(context: Context, corpus: str, span: str) -> pl.DataFrame:
    """The span's Events with their cutoffs."""
    tables = context.tables
    events = tables.read("events", [corpus]).join(
        tables.read("event_features", [corpus], ["event_id", "cutoff"]), on="event_id"
    )
    return events if span == HOLDOUT_SPAN else events.filter(pl.col("day0") < FINAL_HOLDOUT_START)


def _with_state(context: Context, firms: pl.DataFrame, columns: Sequence[str]) -> pl.DataFrame:
    """Each firm's latest company features known before the Event's cutoff."""
    state = context.tables.read("company_features", columns=("cik", "known_at", *columns))
    return latest_known(firms, state, "cutoff", ["cik"], "firm").drop("known_at_firm")


def _industries(context: Context) -> pl.DataFrame:
    return context.tables.read("universe", columns=("session", "cik", "sic")).select(
        pl.col("session").alias("day0"),
        "cik",
        pl.col("sic").str.slice(0, 3).alias("sic3"),
        pl.col("sic").alias("sic4"),
    )


def panel(
    context: Context, events: pl.DataFrame, pairs: pl.DataFrame, measured: pl.DataFrame
) -> pl.DataFrame:
    """The Explanatory panel of some Events, pairs and outcomes."""
    tables = context.tables
    firms = with_outcomes(measured_firms(pairs, measured), measured).join(
        events.select("event_id", "day0", "cutoff"), on="event_id"
    )
    if firms.is_empty():
        return pl.DataFrame(schema=PANEL_SCHEMA)
    industries = _industries(context)
    rows = _with_state(context, firms, ("size_group", *FIRM_CONTROLS)).join(
        industries, on=["day0", "cik"], how="left"
    )
    rows = rows.join(
        industries.select("day0", pl.col("cik").alias("source_cik"), pl.col("sic3").alias("_s3")),
        on=["day0", "source_cik"],
        how="left",
    )
    returns = (
        pl.scan_parquet(tables.glob("universe"))
        .filter(pl.col("in_universe"))
        .select("cik", "session", "ret")
        .collect()
    )
    rows = pair_correlations(returns, rows, tables.read("sessions"))
    similar = tables.partitions("product_similarity")
    peers = (
        tables.read("product_similarity", columns=("as_of", "cik", "peer", "similarity")).unique(
            ["as_of", "cik", "peer"]
        )
        if similar
        else pl.DataFrame(schema=PRODUCT_PEERS_SCHEMA)
    )
    found = peers_at(
        peers,
        rows.select("cik", pl.col("source_cik").alias("peer"), pl.col("cutoff").alias("moment")),
    )
    return (
        rows.with_columns(
            (pl.col("sic3") == pl.col("_s3")).fill_null(False).alias("same_sic3"),
            pl.col("correlation_partner").fill_null(False),
            found.get_column("product_peer").fill_null(False),
        )
        .select(PANEL_SCHEMA.keys())
        .cast(pl.Schema(PANEL_SCHEMA))
        .sort("event_id", "cik")
    )


def _explanatory_panel(context: Context, partition: str) -> pl.DataFrame:
    corpus, span = _parts(partition)
    _gate(span)
    events = _events(context, corpus, span)
    kept = events.select("event_id")
    return panel(
        context,
        events,
        context.tables.read("event_pairs", [corpus]).join(kept, on="event_id", how="semi"),
        context.tables.read("outcomes", [corpus]).join(kept, on="event_id", how="semi"),
    )


def _source_panel(context: Context, partition: str) -> pl.DataFrame:
    corpus, span = _parts(partition)
    _gate(span)
    tables = context.tables
    events = _events(context, corpus, span).select(
        "event_id", "cik", "day0", "cutoff", "accessions"
    )
    weight = pl.col("magnitude").replace_strict(MAGNITUDE_WEIGHTS, return_dtype=pl.Float64)
    reiterated = pl.col("novelty") == "reiterated"
    weights = (
        tables.read("shock_cards", [corpus], CARD_COLUMNS[:-1])
        .group_by("event_id")
        .agg(
            weight.filter(~reiterated).sum().alias("novel_weight"),
            weight.filter(reiterated).sum().alias("reiterated_weight"),
        )
    )
    development = (
        tables.read("gold_sample")
        .filter(pl.col("component") == "shock_cards", pl.col("split") == "development")
        .get_column("accession")
        .unique()
        .to_list()
    )
    own = (
        tables.read("outcomes", [corpus])
        .filter(pl.col("role") == "source")
        .select("event_id", "qualified", pl.col("announcement_car").alias("source_reaction"))
    )
    content = tables.read("event_content", [content_partition(corpus, Moment.POST_REACTION)])
    rows = (
        events.join(own, on="event_id")
        .join(
            content.select(
                "event_id",
                *SURPRISE_COLUMNS,
                *GUIDANCE_COLUMNS,
                "guidance_initiated",
                "guidance_withdrawn",
            ),
            on="event_id",
        )
        .join(weights, on="event_id", how="left")
        .join(_industries(context).drop("sic4"), on=["day0", "cik"], how="left")
        .with_columns(
            pl.col("novel_weight", "reiterated_weight").fill_null(0.0),
            pl.col("accessions")
            .list.eval(pl.element().is_in(development))
            .list.any()
            .alias("seen"),
        )
    )
    return (
        _with_state(context, rows, ("log_market_cap", "beta", "idiosyncratic_vol_60"))
        .select(SOURCE_SCHEMA.keys())
        .cast(pl.Schema(SOURCE_SCHEMA))
        .sort("event_id")
    )


class _Shocks:
    """The Events' shock terms, by specification."""

    def __init__(self, context: Context, corpus: str) -> None:
        tables = context.tables
        self.content = tables.read(
            "event_content", [content_partition(corpus, Moment.POST_REACTION)]
        )
        self.acquired = acquisitions(
            tables.read("shock_cards", [corpus], CARD_COLUMNS),
            tables.read("event_pairs", [corpus]),
            MAGNITUDE_WEIGHTS,
        )

    def of(self, run=MAIN) -> pl.DataFrame:
        return shock_table(self.content, self.acquired, run)


def _hypothesis_tests(context: Context, partition: str) -> pl.DataFrame:
    corpus, span = _parts(partition)
    _gate(span)
    tables = context.tables
    firms = tables.read("explanatory_panel", [partition])
    shocks = _Shocks(context, corpus)
    main = shocks.of()
    parts = [source_tests(tables.read("source_panel", [partition]), main)]
    for run in (MAIN, *DRIFT, *ROBUSTNESS):
        parts.append(propagation_tests(firms, shocks.of(run), run))
    if span == HOLDOUT_SPAN:
        parts.append(moderated_tests(firms, main, "holdout"))
    recognized = (
        tables.read("reidentifications", columns=("event_id", "reidentified"))
        if tables.partitions("reidentifications")
        else None
    )
    if recognized is not None:
        known = firms.join(
            recognized.group_by("event_id").agg(pl.col("reidentified").any()), on="event_id"
        )
        parts.append(moderated_tests(known, main, "reidentified"))
    return pl.concat(parts)


def _placebo_tests(context: Context, partition: str) -> pl.DataFrame:
    corpus, name = _parts(partition)
    require_frozen()
    tables = context.tables
    events = _events(context, corpus, MAIN_SPAN)
    pairs, moved = (
        _pseudo(context, corpus, events)
        if name == PSEUDO
        else (_rewired(context, corpus, events, int(name.removeprefix("rewired_"))), events)
    )
    returns, market, factors = benchmark_inputs(context)
    windows = moved.select("event_id", "day0", "window_end")
    measured = pl.concat(
        [
            moved.select("event_id", "cik", pl.lit("source").alias("role")),
            pairs.select("event_id", "cik", "role").unique(),
        ]
    ).join(windows, on="event_id")
    found = outcomes(
        measured,
        tables.read("universe", columns=("session", "cik", "security", "close", "volume")),
        returns,
        market,
        factors,
        tables.read("sessions"),
        tables.read("final_returns"),
    )
    tests = propagation_tests(
        panel(context, moved, pairs, found), _Shocks(context, corpus).of(), MAIN, details=False
    )
    return tests.with_columns(pl.lit(name).alias("run"))


def _pseudo(
    context: Context, corpus: str, events: pl.DataFrame
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The Events' own pairs, with each Event moved to a day of its year without one."""
    moved = pseudo_events(events, context.tables.read("sessions"), PSEUDO_SEED)
    cutoffs = moved.join(
        context.tables.read("sessions").select(
            pl.col("session").alias("day0"), pl.col("open_at").alias("cutoff")
        ),
        on="day0",
    )
    pairs = context.tables.read("event_pairs", [corpus])
    return pairs.join(cutoffs.select("event_id"), on="event_id", how="semi"), cutoffs


def _rewired(context: Context, corpus: str, events: pl.DataFrame, seed: int) -> pl.DataFrame:
    """The Events' pairs under a Rewired placebo of the Links between Listed firms."""
    tables = context.tables
    links = renewal_periods(tables)
    if links is None:
        return tables.read("event_pairs", [corpus]).clear()
    evidence, periods = links
    listed = periods.filter(pl.col("a_cik").is_not_null(), pl.col("b_cik").is_not_null())
    swapped = rewire(
        listed.select("link_id", "link_type", "a_cik", "b_cik").unique("link_id").sort("link_id"),
        seed,
    )
    placebo = listed.drop("b_cik").join(swapped.select("link_id", "b_cik"), on="link_id")
    every = pl.concat(
        [
            tables.read("event_filings")
            .filter(~pl.col("needs_classification"))
            .select("cik", "day0", "window_end"),
            tables.read("events", [corpus]).select("cik", "day0", "window_end"),
        ]
    ).unique()
    return event_pairs(
        events,
        placebo.select(periods.columns),
        confirmed_delistings(tables.read("filings", columns=("cik", "form", "accepted_at"))),
        evidence,
        tables.read(
            "universe", columns=("session", "cik", "in_universe", "sic", "market_cap", "close")
        ),
        every,
        # News of a placebo's firms serves no test of it.
        pl.DataFrame(schema={"cik": pl.Int64(), "reacting": pl.Date()}),
        pl.DataFrame(schema={"cik": pl.Int64(), "created_at": pl.Datetime("us", "UTC")}),
        tables.read("sessions", columns=("session", "close_at")),
    )


def _drift_portfolios(context: Context, partition: str) -> pl.DataFrame:
    corpus, span = _parts(partition)
    _gate(span)
    tables = context.tables
    events = _events(context, corpus, span).select("event_id", "window_end")
    targets = tables.read("explanatory_panel", [partition]).filter(
        pl.col("qualified"), pl.any_horizontal(ROLES)
    )
    securities = tables.read("outcomes", [corpus], ["event_id", "cik", "security"]).unique()
    signals = (
        targets.join(_Shocks(context, corpus).of(), on="event_id")
        .with_columns(aligned_columns())
        .with_columns(
            pl.sum_horizontal(
                pl.col(f"aligned_{role}") * pl.col(role).cast(pl.Float64) for role in ROLES
            ).alias("signal")
        )
        .join(events, on="event_id")
        .join(securities, on=["event_id", "cik"])
        .select("security", "window_end", "signal")
    )
    returns, _, _ = benchmark_inputs(context)
    return drift_portfolios(
        signals,
        returns.select("security", "session", "ret"),
        tables.read("effective_spreads"),
        tables.read("french_factors"),
        tables.read("sessions"),
    )


def _spans(context: Context) -> list[str]:
    corpus = context.settings.corpus
    names = (MAIN_SPAN, HOLDOUT_SPAN) if is_opened() else (MAIN_SPAN,)
    return [f"{corpus}-{name}" for name in names]


def placebo_partitions(context: Context) -> list[str]:
    corpus = context.settings.corpus
    return [f"{corpus}-{PSEUDO}", *(f"{corpus}-rewired_{seed}" for seed in REWIRED_SEEDS)]


def _corpus_reads(*datasets: str, spans: Sequence[str] = ()):
    def reads(_: Context, partition: str) -> dict[str, Read]:
        corpus, _name = _parts(partition)
        found: dict[str, Read] = {dataset: [corpus] for dataset in datasets}
        if "event_content" in found:
            found["event_content"] = [content_partition(corpus, Moment.POST_REACTION)]
        return {**found, **{dataset: [partition] for dataset in spans}}

    return reads


EFFECTIVE_SPREADS = Step(
    name="effective_spreads",
    version="1",
    compute=_effective_spreads,
    partitions=lambda _: ["all"],
    inputs=("daily_bars", "securities"),
    checks=(
        checks.schema(EFFECTIVE_SPREADS_SCHEMA),
        checks.not_null(*EFFECTIVE_SPREADS_SCHEMA),
        checks.unique("security", "month"),
        checks.in_range("spread", 0.0),
    ),
)
EXPLANATORY_PANEL = Step(
    name="explanatory_panel",
    version="1",
    compute=_explanatory_panel,
    partitions=_spans,
    inputs=(
        "events",
        "event_features",
        "event_pairs",
        "outcomes",
        "company_features",
        "universe",
        "product_similarity",
        "sessions",
    ),
    reads=_corpus_reads("events", "event_features", "event_pairs", "outcomes"),
    checks=(
        checks.schema(PANEL_SCHEMA),
        checks.not_null("event_id", "cik", *ROLES, "qualified", "own_event"),
        checks.unique("event_id", "cik"),
    ),
)
SOURCE_PANEL = Step(
    name="source_panel",
    version="1",
    compute=_source_panel,
    partitions=_spans,
    inputs=(
        "events",
        "event_features",
        "event_content",
        "shock_cards",
        "outcomes",
        "company_features",
        "universe",
        "gold_sample",
    ),
    reads=_corpus_reads("events", "event_features", "event_content", "shock_cards", "outcomes"),
    checks=(
        checks.schema(SOURCE_SCHEMA),
        checks.not_null("event_id", "cik", "novel_weight", "reiterated_weight", "seen"),
        checks.unique("event_id"),
    ),
)
HYPOTHESIS_TESTS = Step(
    name="hypothesis_tests",
    version="1",
    compute=_hypothesis_tests,
    partitions=_spans,
    inputs=(
        "explanatory_panel",
        "source_panel",
        "event_content",
        "shock_cards",
        "event_pairs",
        "reidentifications",
    ),
    reads=_corpus_reads(
        "event_content",
        "shock_cards",
        "event_pairs",
        spans=("explanatory_panel", "source_panel"),
    ),
    checks=(
        checks.schema(TESTS_SCHEMA),
        checks.not_null("hypothesis", "run", "outcome", "verdict"),
    ),
)
PLACEBO_TESTS = Step(
    name="placebo_tests",
    version="1",
    compute=_placebo_tests,
    partitions=placebo_partitions,
    inputs=(
        "events",
        "event_features",
        "event_pairs",
        "event_content",
        "event_filings",
        "shock_cards",
        "link_evidence",
        "resolved_link_records",
        "annual_reports",
        "filings",
        "universe",
        "company_features",
        "product_similarity",
        "daily_returns",
        "securities",
        "french_factors",
        "final_returns",
        "sessions",
    ),
    reads=_corpus_reads("events", "event_features", "event_pairs", "event_content", "shock_cards"),
    checks=(checks.schema(TESTS_SCHEMA),),
)
DRIFT_PORTFOLIOS = Step(
    name="drift_portfolios",
    version="1",
    compute=_drift_portfolios,
    partitions=_spans,
    inputs=(
        "events",
        "event_features",
        "explanatory_panel",
        "event_content",
        "shock_cards",
        "event_pairs",
        "outcomes",
        "daily_returns",
        "securities",
        "french_factors",
        "effective_spreads",
        "sessions",
    ),
    reads=_corpus_reads(
        "events",
        "event_features",
        "event_content",
        "shock_cards",
        "event_pairs",
        "outcomes",
        spans=("explanatory_panel",),
    ),
    checks=(checks.schema(DRIFT_PORTFOLIOS_SCHEMA), checks.unique("horizon", "costs")),
)

STEPS = (
    EFFECTIVE_SPREADS,
    EXPLANATORY_PANEL,
    SOURCE_PANEL,
    HYPOTHESIS_TESTS,
    PLACEBO_TESTS,
    DRIFT_PORTFOLIOS,
)
