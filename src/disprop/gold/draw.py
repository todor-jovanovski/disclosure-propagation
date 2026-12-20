"""Drawing the Gold set: the units, then the items labeled within them (spec 9.1, ADR-0012).

The draw has two phases, because some strata are known only once a unit's documents are read.
Units come first, from the frames: 50 annual reports, pools of 6-Ks and of 8-Ks whose only Event
item is 5.02, and an ordered reserve of Shock card disclosures. Their documents are then fetched
as the gold corpus, and the items follow: every passage of the reports that the filter selects
with a sample of those it rejects, by which of its signals they lack; 6-Ks and 5.02 filings from
the pools, most of them passing the keyword screen and some failing it, so the screens' recall
can be measured; and the reserve's disclosures that are Events or pass the screen towards being
one, labeled in reserve order until each stratum has its quota of Events.

Each unit and item keeps its chance of being drawn, so estimates can be weighted back to the
corpus, and a random fifth of each component's items per split is labeled blind.
"""

from dataclasses import dataclass

import polars as pl

from disprop.gold import frames
from disprop.gold.keys import with_passage_keys
from disprop.gold.sampling import (
    DEVELOPMENT_SHARE,
    ERAS,
    SPLITS,
    allocate,
    blind_keys,
    stratified,
    uniform,
)
from disprop.gold.store import ITEM_COLUMNS, UNIT_COLUMNS
from disprop.steps.annual_reports import listed_filers
from disprop.tables import Tables

ANNUAL_REPORTS = "annual_reports"
SIX_K = "six_k"
OFFICER_CHANGE = "officer_change"
SHOCK_CARDS = "shock_cards"
DRAWN_COMPONENTS = (ANNUAL_REPORTS, SIX_K, OFFICER_CHANGE, SHOCK_CARDS)

# Labeled sizes (spec 9.1); the 6-K and 5.02 pools are what their documents are fetched for.
ANNUAL_REPORT_COUNT = 50
REJECTED_PASSAGE_COUNT = 1_000
SIX_K_COUNT = 200
SIX_K_POOL = 800
OFFICER_CHANGE_COUNT = 100
OFFICER_CHANGE_POOL = 400
SHOCK_CARD_COUNT = 100
# Screen outcomes of the labeled 6-Ks and 5.02 filings: mostly what the Research model reads,
# some of what the screen keeps from it.
SCREEN_SHARES = {"passed": 0.75, "rejected": 0.25}
# Rejected passages by the filter signal they lack: an organization name with no relationship
# word, a relationship word with no organization name the filter knows, or neither. Missed
# relationships are likeliest in the first two, so they are sampled more heavily.
REJECTED_SHARES = {"names": 0.2, "relationship": 0.6, "neither": 0.2}
# Shock card kinds: Earnings Events on 8-K are most Events; 6-K releases come from foreign filers.
SHOCK_KIND_SHARES = {frames.EARNINGS_8K: 0.6, frames.SIX_K: 0.2, frames.MATERIAL: 0.2}
# Reserve per quota: most 6-Ks release no results, and most 5.02 filings change no CEO or CFO.
SHOCK_RESERVE = {frames.EARNINGS_8K: 1, frames.SIX_K: 8, frames.MATERIAL: 5}
IMPLICIT = ("sector", "size_tercile")


def split_sizes(total: int) -> dict[str, int]:
    development = round(total * DEVELOPMENT_SHARE)
    return {SPLITS[0]: development, SPLITS[1]: total - development}


def _equal_by_era(total: int, present: set[str]) -> dict[str, int]:
    return allocate(total, {name: 1.0 if name in present else 0.0 for name, _ in ERAS})


def _units(frame: pl.DataFrame, component: str) -> pl.DataFrame:
    return frame.with_columns(pl.lit(component).alias("component")).select(
        [
            pl.col(name).cast(dtype) if name in frame.columns or name == "component"
            else pl.lit(None, dtype).alias(name)
            for name, dtype in UNIT_COLUMNS.items()
        ]
    )  # fmt: skip


def draw_annual_reports(frame: pl.DataFrame, seed: int) -> pl.DataFrame:
    """50 reports per split's share, equal by era, filer types in proportion with one at least."""
    parts: list[pl.DataFrame] = []
    for split, total in split_sizes(ANNUAL_REPORT_COUNT).items():
        units = frame.filter(pl.col("split") == split)
        counts = units.group_by("era", "filer_type").len()
        allocation: dict[tuple[object, ...], int] = {}
        for era, size in _equal_by_era(total, set(counts.get_column("era"))).items():
            types = counts.filter(pl.col("era") == era)
            weights = dict(zip(types["filer_type"], types["len"], strict=True))
            for filer_type, count in allocate(size, weights, minimum=1).items():
                allocation[(era, filer_type)] = count
        parts.append(
            stratified(units, allocation, ("era", "filer_type"), IMPLICIT, seed, f"reports/{split}")
        )
    return _units(pl.concat(parts), ANNUAL_REPORTS)


def draw_pool(frame: pl.DataFrame, component: str, total: int, seed: int) -> pl.DataFrame:
    """A pool equal by era, whose documents are read before its items are drawn."""
    parts: list[pl.DataFrame] = []
    for split, size in split_sizes(total).items():
        units = frame.filter(pl.col("split") == split)
        allocation = {
            (era,): count
            for era, count in _equal_by_era(size, set(units.get_column("era"))).items()
        }
        parts.append(
            stratified(units, allocation, ("era",), IMPLICIT, seed, f"{component}/{split}")
        )
    return _units(pl.concat(parts), component)


def draw_shock_cards(frame: pl.DataFrame, seed: int) -> pl.DataFrame:
    """Each stratum's reserve in random order: quota Events by kind, equal by era."""
    parts: list[pl.DataFrame] = []
    for split, total in split_sizes(SHOCK_CARD_COUNT).items():
        units = frame.filter(pl.col("split") == split)
        quotas: dict[tuple[object, ...], int] = {}
        for kind, size in allocate(total, SHOCK_KIND_SHARES).items():
            present = set(units.filter(pl.col("kind") == kind).get_column("era"))
            for era, count in _equal_by_era(size, present).items():
                quotas[(kind, era)] = count
        reserves = {key: count * SHOCK_RESERVE[str(key[0])] for key, count in quotas.items()}
        drawn = stratified(units, reserves, ("kind", "era"), IMPLICIT, seed, f"shock/{split}")
        quota_of = {"/".join(str(value) for value in key): count for key, count in quotas.items()}
        parts.append(
            drawn.with_columns(
                pl.col("stratum").replace_strict(quota_of, return_dtype=pl.Int64).alias("quota"),
                pl.struct("stratum", "key")
                .map_elements(
                    lambda row: uniform(seed, f"reserve/{row['stratum']}", row["key"]),
                    return_dtype=pl.Float64,
                )
                .alias("_order"),
            )
            .with_columns(
                pl.col("_order").rank("ordinal").over("stratum").cast(pl.Int64).alias("reserve")
            )
            .drop("_order")
        )
    return _units(pl.concat(parts), SHOCK_CARDS)


@dataclass(frozen=True)
class Frames:
    annual_reports: pl.DataFrame
    six_k: pl.DataFrame
    officer_change: pl.DataFrame
    shock_cards: pl.DataFrame


def draw_units(sampled: Frames, seed: int) -> pl.DataFrame:
    """Phase one: every component's units."""
    return pl.concat(
        [
            draw_annual_reports(sampled.annual_reports, seed),
            draw_pool(sampled.six_k, SIX_K, SIX_K_POOL, seed),
            draw_pool(sampled.officer_change, OFFICER_CHANGE, OFFICER_CHANGE_POOL, seed),
            draw_shock_cards(sampled.shock_cards, seed),
        ]
    ).sort("component", "split", "stratum", "accepted_at", "accession")


def rejected_signal(names: pl.Expr, relationship: pl.Expr, concentration: pl.Expr) -> pl.Expr:
    """Which filter signal a rejected passage has: names, relationship words, or neither."""
    return (
        pl.when(names.list.len() > 0)
        .then(pl.lit("names"))
        .when((relationship.list.len() > 0) | (concentration.list.len() > 0))
        .then(pl.lit("relationship"))
        .otherwise(pl.lit("neither"))
    )


def _items(frame: pl.DataFrame, component: str) -> pl.DataFrame:
    return frame.with_columns(pl.lit(component).alias("component")).select(
        [
            pl.col(name).cast(dtype) if name in frame.columns or name == "component"
            else pl.lit(None, dtype).alias(name)
            for name, dtype in ITEM_COLUMNS.items()
        ]
    )  # fmt: skip


def passage_items(units: pl.DataFrame, passages: pl.DataFrame, seed: int) -> pl.DataFrame:
    """Every selected passage of the reports, and a sample of the rejected ones per split.

    `passages` holds the reports' passages with their `passage_key`.
    """
    reports = units.filter(pl.col("component") == ANNUAL_REPORTS).select("accession", "split")
    joined = passages.join(reports, on="accession").with_columns(
        (pl.col("accession") + ":" + pl.col("passage_key")).alias("item")
    )
    selected = joined.filter(pl.col("selected")).with_columns(
        pl.lit("selected").alias("item_stratum"),
        pl.lit(1, pl.Int64).alias("item_population"),
        pl.lit(1, pl.Int64).alias("item_sample"),
    )
    rejected = joined.filter(~pl.col("selected")).with_columns(
        rejected_signal(pl.col("names"), pl.col("relationship"), pl.col("concentration")).alias(
            "signal"
        ),
        pl.col("item").alias("key"),
    )
    parts = [selected]
    for split, total in split_sizes(REJECTED_PASSAGE_COUNT).items():
        pool = rejected.filter(pl.col("split") == split)
        shares = allocate(total, REJECTED_SHARES)
        allocation = {(signal,): count for signal, count in shares.items()}
        drawn = stratified(
            pool, allocation, ("signal",), ("accession", "passage"), seed, f"passages/{split}"
        )
        parts.append(
            drawn.with_columns(
                pl.col("stratum").alias("item_stratum"),
                pl.col("stratum_population").alias("item_population"),
                pl.col("stratum_sample").alias("item_sample"),
            )
        )
    return _items(pl.concat(parts, how="diagonal_relaxed"), ANNUAL_REPORTS)


def screened_items(
    units: pl.DataFrame, screens: pl.DataFrame, component: str, total: int, seed: int
) -> pl.DataFrame:
    """A pool's items: by screen outcome per split, spread over era and sector.

    The pool was spread over size when it was drawn, and units keep no size tercile (ADR-0023).
    """
    pool = units.filter(pl.col("component") == component).join(
        screens.select("accession", "passed"), on="accession"
    )
    parts: list[pl.DataFrame] = []
    for split, size in split_sizes(total).items():
        members = pool.filter(pl.col("split") == split).with_columns(
            pl.when(pl.col("passed")).then(pl.lit("passed")).otherwise(pl.lit("rejected"))
            .alias("outcome"),
            pl.col("accession").alias("key"),
        )  # fmt: skip
        allocation = {(outcome,): count for outcome, count in allocate(size, SCREEN_SHARES).items()}
        drawn = stratified(
            members, allocation, ("outcome",), ("era", "sector"), seed, f"{component}/{split}"
        )
        parts.append(
            drawn.with_columns(
                pl.col("accession").alias("item"),
                pl.col("stratum").alias("item_stratum"),
                pl.col("stratum_population").alias("item_population"),
                pl.col("stratum_sample").alias("item_sample"),
            )
        )
    return _items(pl.concat(parts), component)


def shock_card_items(units: pl.DataFrame, screens: pl.DataFrame) -> pl.DataFrame:
    """The reserve's disclosures that are Events, or pass the screen towards being one."""
    reserve = units.filter(pl.col("component") == SHOCK_CARDS).join(
        screens.select("accession", "passed"), on="accession", how="left"
    )
    kept = reserve.filter(~pl.col("needs_classification") | pl.col("passed").fill_null(False))
    return _items(
        kept.with_columns(
            pl.col("accession").alias("item"),
            pl.col("stratum").alias("item_stratum"),
            pl.lit(1, pl.Int64).alias("item_population"),
            pl.lit(1, pl.Int64).alias("item_sample"),
        ),
        SHOCK_CARDS,
    )


def with_blind(items: pl.DataFrame, seed: int) -> pl.DataFrame:
    """Mark a random fifth of each component's items per split as blind."""
    parts: list[pl.DataFrame] = []
    for (component, split), group in items.group_by("component", "split"):
        blind = blind_keys(group.get_column("item").to_list(), seed, f"{component}/{split}")
        parts.append(group.with_columns(pl.col("item").is_in(sorted(blind)).alias("blind")))
    return pl.concat(parts)


def draw_items(
    units: pl.DataFrame, passages: pl.DataFrame, screens: pl.DataFrame, seed: int
) -> pl.DataFrame:
    """Phase two: the items labeled within the units.

    `passages` holds the reports' passages with `passage_key`, and `screens` each pool and reserve
    disclosure's screen outcome.
    """
    items = pl.concat(
        [
            passage_items(units, passages, seed),
            screened_items(units, screens, SIX_K, SIX_K_COUNT, seed),
            screened_items(units, screens, OFFICER_CHANGE, OFFICER_CHANGE_COUNT, seed),
            shock_card_items(units, screens),
        ]
    )
    return with_blind(items, seed).sort("component", "split", "accession", "passage", "item")


def frames_from(tables: Tables, seed: int) -> Frames:
    """Every component's frame, as the store holds the full corpus now."""
    filings = tables.read("filings")
    filers = listed_filers(tables, filings)
    sizes = frames.universe_sizes(tables)
    sessions = tables.read("sessions")
    disclosures = frames.disclosure_units(tables.read("event_filings"), filings, filers)

    def strata(units: pl.DataFrame) -> pl.DataFrame:
        return frames.with_strata(units, sizes, sessions, seed)

    return Frames(
        annual_reports=strata(frames.annual_report_units(filings, filers)),
        six_k=strata(frames.six_k_units(disclosures)),
        officer_change=strata(frames.officer_change_units(disclosures)),
        shock_cards=strata(frames.shock_card_units(disclosures)),
    )


def corpus_passages(tables: Tables, units: pl.DataFrame) -> pl.DataFrame:
    """The sampled reports' passages, with their keys; every report's must be built."""
    accessions = units.filter(pl.col("component") == ANNUAL_REPORTS).get_column("accession")
    _require(tables, "annual_report_passages", accessions.to_list())
    return with_passage_keys(tables.read("annual_report_passages", accessions.to_list()))


def corpus_screens(tables: Tables, units: pl.DataFrame) -> pl.DataFrame:
    """The screens of the pools and of the reserve's disclosures that need classification."""
    needed = units.filter(
        pl.col("component").is_in([SIX_K, OFFICER_CHANGE])
        | ((pl.col("component") == SHOCK_CARDS) & pl.col("needs_classification"))
    ).get_column("accession")
    accessions = sorted(set(needed.to_list()))
    _require(tables, "disclosure_screens", accessions)
    return tables.read("disclosure_screens", accessions).select("accession", "passed")


def _require(tables: Tables, dataset: str, partitions: list[str]) -> None:
    missing = [partition for partition in partitions if not tables.exists(dataset, partition)]
    if missing:
        raise RuntimeError(
            f"{len(missing)} partitions of {dataset} are missing, such as {missing[0]}: run the "
            f"document steps with DISPROP_CORPUS=gold first"
        )
