"""The signed intensity of an Event's shocks (spec 6.5): one number per Channel, Scope and timing.

A cell's intensity is the sum over its Shock statements of the sign of their Quantity direction
times a magnitude weight times a Novelty weight, the weights fixed before the freeze (spec 21):
1, 2 and 3 for a minor, moderate and major statement, and 1 for a new or changed one against 0.25
for a reiterated one. A Channel without a quantity direction counts its statements, weighed alike.
It is a weighted sum of the components in an Event's content (`disprop.forecast.content`), so both
tracks read the same statements.
"""

from collections.abc import Sequence

import numpy as np
import polars as pl

from disprop.forecast.content import (
    CHANNELS,
    DIRECTED_CELLS,
    MAGNITUDES,
    UNDIRECTED,
    UNDIRECTED_CELLS,
)

MAGNITUDE_WEIGHTS = {"minor": 1.0, "moderate": 2.0, "major": 3.0}
STANDING_WEIGHTS = {"novel": 1.0, "reiterated": 0.25}
TIMINGS = ("realized", "forward_looking")

# A cell of the Sign matrix's content: a Channel and Scope over both timings, or a cell of a
# Channel without a quantity direction.
SHOCKS: tuple[str, ...] = (
    *(
        f"{channel}_{scope}"
        for channel in CHANNELS
        if channel not in UNDIRECTED
        for scope in ("firm_specific", "market_wide", "economy_wide")
    ),
    *UNDIRECTED_CELLS,
)


def components(cell: str) -> dict[str, float]:
    """The content columns a cell's intensity sums, each with its weight."""
    return {
        f"net_{cell}_{magnitude}_{standing}": weight * standing_weight
        for magnitude, weight in ((name, MAGNITUDE_WEIGHTS[name]) for name in MAGNITUDES)
        for standing, standing_weight in STANDING_WEIGHTS.items()
    }


def shock_components(shock: str) -> dict[str, float]:
    """The content columns behind a Sign matrix shock, over both timings."""
    if shock in UNDIRECTED_CELLS:
        return components(shock)
    return {
        column: weight
        for timing in TIMINGS
        for column, weight in components(f"{shock}_{timing}").items()
    }


def intensity_weights(columns: Sequence[str], shocks: Sequence[str] = SHOCKS) -> np.ndarray:
    """A matrix that turns a table of these content columns into the shocks' intensities, one
    column per shock."""
    place = {column: position for position, column in enumerate(columns)}
    weights = np.zeros((len(columns), len(shocks)), dtype=np.float32)
    for position, shock in enumerate(shocks):
        for column, weight in shock_components(shock).items():
            weights[place[column], position] = weight
    return weights


def cell_intensities(content: pl.DataFrame) -> pl.DataFrame:
    """Each Event's intensity in every Channel, Scope and timing (`event_id` and one column per
    cell of `DIRECTED_CELLS` and `UNDIRECTED_CELLS`)."""
    return content.select(
        "event_id",
        *(
            pl.sum_horizontal(
                pl.col(column).cast(pl.Float64) * weight
                for column, weight in components(cell).items()
            ).alias(cell)
            for cell in (*DIRECTED_CELLS, *UNDIRECTED_CELLS)
        ),
    )
