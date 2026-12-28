"""What a forecaster reads of a forecast's rows (spec 11.3).

The main model reads every feature. An ablation reads the same rows without a part of them, so two
forecasters' losses still pair up row by row and their difference is what that part is worth:

- Content: without the Shock statements, or with FinBERT's tone of the disclosures in their place.
  The surprise measures and the guidance changes stay in all of them, since the question is what the
  statements add to the numbers (H2a, H4b).
- Network: without everything the extracted Links state (role, attributes, evidence, mentions, the
  Target's Link count and its past Transfer along the Link), with one baseline network's connection
  in their place, or with all three.

The linear twin reads the firms' state, the regime, the Link and the surprise measures, with the
theory's interactions alone: each Sign matrix shock's signed intensity by the Target's role, by its
Dependency and, for Supply shocks reaching a Customer, by Input specificity. A baseline reads its
one location, in units of the firm's volatility.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from disprop.dependency import CUSTOMER_SCALE, SUPPLIER_SCALE
from disprop.forecast.content import STATEMENT_COLUMNS
from disprop.forecast.rows import FLOWS, ForecastRows
from disprop.forecast.tasks import TARGET_ROLES
from disprop.intensities import SHOCKS, intensity_weights
from disprop.network import LEVELS


@dataclass(frozen=True)
class Matrix:
    """The columns a model reads, each with its name and feature group."""

    values: np.ndarray = field(repr=False)
    names: list[str]
    groups: list[str]


@dataclass(frozen=True)
class Reading:
    name: str
    # Raised when the columns change, so that forecasts made from the old ones go stale.
    version: int
    of: Callable[[ForecastRows], Matrix] = field(compare=False)


STATEMENTS = frozenset({*STATEMENT_COLUMNS, "mentions", "mentions_at_release"})
# What only the extracted network knows of a pair.
EXTRACTED = frozenset(
    {
        *(f"role_{role}" for role in TARGET_ROLES),
        *(f"flow_{flow}" for flow in FLOWS),
        *LEVELS,
        "revenue_share",
        "disclosed_by_source",
        "disclosed_by_target",
        "link_reports",
        "link_age_days",
        "mentions",
        "mentions_at_release",
        "target_links",
        "target_unnamed_share",
        "target_past_transfer",
        "target_past_transfer_size",
        "target_past_transfers",
    }
)
INDUSTRY = frozenset({"same_sic3"})
SIMILARITY = frozenset({"product_peer", "product_similarity"})
CORRELATION = frozenset({"return_correlation", "correlation_partner"})
SENTIMENT = ("sentiment_net_tone", "sentiment_positive", "sentiment_negative")


def _everything(rows: ForecastRows) -> Matrix:
    return Matrix(rows.features, rows.names, rows.groups)


def _without(dropped: frozenset[str], extra: tuple[str, ...] = ()) -> Callable[..., Matrix]:
    """The features but the dropped ones, with some of the extra columns after them."""

    def read(rows: ForecastRows) -> Matrix:
        kept = [index for index, name in enumerate(rows.names) if name not in dropped]
        added = [rows.extra(name) for name in extra]
        if any(np.isnan(column).all() for column in added):
            raise RuntimeError(f"no row has {', '.join(extra)}: run finbert_tone first")
        values = np.empty((len(rows.features), len(kept) + len(added)), dtype=np.float32)
        values[:, : len(kept)] = rows.features[:, kept]
        for position, column in enumerate(added, len(kept)):
            values[:, position] = column
        return Matrix(
            values,
            [*(rows.names[index] for index in kept), *extra],
            [*(rows.groups[index] for index in kept), *["content"] * len(extra)],
        )

    return read


EVERYTHING = Reading("everything", 1, _everything)
NO_STATEMENTS = Reading("no_statements", 1, _without(STATEMENTS))
SENTIMENT_ONLY = Reading("sentiment", 1, _without(STATEMENTS, SENTIMENT))
BASELINE_NETWORKS = Reading("baseline_networks", 1, _without(EXTRACTED))
INDUSTRY_NETWORK = Reading("industry", 1, _without(EXTRACTED | SIMILARITY | CORRELATION))
SIMILARITY_NETWORK = Reading("similarity", 1, _without(EXTRACTED | INDUSTRY | CORRELATION))
CORRELATION_NETWORK = Reading("correlation", 1, _without(EXTRACTED | INDUSTRY | SIMILARITY))


def _in_units(rows: ForecastRows, location: np.ndarray) -> Matrix:
    """A location in units of the firm's volatility, zero where either is unknown."""
    volatility = rows.volatility
    units = np.where(volatility > 0, volatility, np.nan)
    values = np.nan_to_num(location / units, nan=0.0).astype(np.float32)
    return Matrix(values[:, None], ["location"], ["prices"])


def _moves_with_source(rows: ForecastRows) -> Matrix:
    return _in_units(rows, rows.column("source_reaction") * rows.column("return_correlation"))


def _industry_transfer(rows: ForecastRows) -> Matrix:
    return _in_units(rows, rows.extra("industry_transfer"))


SOURCE_CORRELATION = Reading("source_correlation", 1, _moves_with_source)
INDUSTRY_TRANSFER = Reading("industry_transfer", 1, _industry_transfer)


def ranks_as(levels: str, scale: dict[str, float], ranks: np.ndarray) -> np.ndarray:
    """An ordered Link attribute's ranks, as the rows hold them, on a numeric scale."""
    stated = [level for level in LEVELS[levels] if level != "not_applicable"]
    values = np.array([scale[level] for level in stated])
    known = ~np.isnan(ranks)
    result = np.full(len(ranks), np.nan)
    result[known] = values[ranks[known].astype(int)]
    return result


def _theory(rows: ForecastRows) -> Matrix:
    """The linear twin's columns."""
    dropped = {*STATEMENT_COLUMNS, *LEVELS, "revenue_share"}
    kept = [index for index, name in enumerate(rows.names) if name not in dropped]
    columns = [rows.features[:, index] for index in kept]
    names = [rows.names[index] for index in kept]
    groups = [rows.groups[index] for index in kept]
    if "statements" not in rows.names:
        # Before the Event there is no content to interact.
        return Matrix(np.column_stack(columns), names, groups)

    place = [rows.names.index(column) for column in STATEMENT_COLUMNS]
    intensities = rows.features[:, place] @ intensity_weights(STATEMENT_COLUMNS)

    def interact(label: str, by: np.ndarray, shocks: tuple[str, ...] = SHOCKS) -> None:
        for shock in shocks:
            columns.append(intensities[:, SHOCKS.index(shock)] * np.nan_to_num(by))
            names.append(f"{shock} x {label}")
            groups.append("content")

    if rows.task.firm == "source":
        interact("source", np.ones(len(rows.features)))
        return Matrix(np.column_stack(columns).astype(np.float32), names, groups)
    supplier, customer = rows.column("role_supplier"), rows.column("role_customer")
    share = rows.column("revenue_share")
    stated = ranks_as("supplier_dependency", SUPPLIER_SCALE, rows.column("supplier_dependency"))
    sells = np.where(np.isnan(share), stated, share) * supplier
    buys = ranks_as("customer_dependency", CUSTOMER_SCALE, rows.column("customer_dependency"))
    specific = LEVELS["specificity"].index("specific") - 1
    for role in TARGET_ROLES:
        interact(role, rows.column(f"role_{role}"))
    interact("supplier's dependency", sells)
    interact("customer's dependency", np.nan_to_num(buys) * customer)
    supply = tuple(shock for shock in SHOCKS if shock.startswith("supply_"))
    interact("specificity", (rows.column("specificity") == specific) * customer, supply)
    return Matrix(np.column_stack(columns).astype(np.float32), names, groups)


THEORY = Reading("theory", 1, _theory)
