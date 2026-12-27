"""The Sign matrix (spec 7): the predicted sign of Transfer for each Source shock and Target role.

Each row names the shocks it covers (`disprop.intensities`) and the direction it is stated in. A
shock's intensity is positive when its Channel's quantity moves up, so a prediction stated for a
quantity moving down flips when read as the sign of a coefficient on the intensity. The rows are
those of docs/preregistration.md, which a test compares with these.

Economy-wide statements, divestitures, spin-offs and acquisitions of other firms than a Competitor
have no prediction; they enter the regressions beside the rows, so that no row carries them.
"""

from dataclasses import dataclass
from typing import Literal

from disprop.intensities import SHOCKS

ROLES = ("supplier", "customer", "competitor")
type Prediction = Literal["-", "0", "+", "?"]
# A shock of its own: an acquisition of a firm that competes with the Source, by a Link.
ACQUIRES_COMPETITOR = "acquires_competitor"


@dataclass(frozen=True)
class Row:
    name: str
    title: str
    shocks: tuple[str, ...]
    # Whether the predictions are stated for the quantity moving up, or for a kind of event.
    up: bool
    predictions: tuple[Prediction, Prediction, Prediction]

    def predicted(self, role: str) -> int | None:
        """The sign of the coefficient on the row's intensity: 1, -1, 0 for no effect, or None
        without a prediction."""
        stated = {"-": -1, "0": 0, "+": 1, "?": None}[self.predictions[ROLES.index(role)]]
        return stated if stated is None or self.up else -stated


def _down(channel: str, scope: str, title: str, *predictions: Prediction) -> Row:
    shocks = (
        tuple(f"{channel}_{one}" for one in ("firm_specific", "market_wide"))
        if scope == "any"
        else (f"{channel}_{scope}",)
    )
    return Row(f"{channel}_{scope}", title, shocks, False, predictions)  # type: ignore[arg-type]


def _up(channel: str, scope: str, title: str, *predictions: Prediction) -> Row:
    return Row(f"{channel}_{scope}", title, (f"{channel}_{scope}",), True, predictions)  # type: ignore[arg-type]


FIRM, MARKET = "firm_specific", "market_wide"
SIGN_MATRIX: tuple[Row, ...] = (
    _down("demand", FIRM, "Demand down, Firm-specific", "-", "0", "+"),
    _down("demand", MARKET, "Demand down, Market-wide", "-", "-", "-"),
    _down("supply", FIRM, "Supply down, Firm-specific", "-", "-", "+"),
    _down("supply", MARKET, "Supply down, Market-wide", "?", "-", "+"),
    _up("input_cost", FIRM, "Input cost up, Firm-specific", "?", "?", "+"),
    _up("input_cost", MARKET, "Input cost up, Market-wide", "?", "?", "-"),
    _down("pricing", FIRM, "Pricing down, Firm-specific", "?", "+", "-"),
    _down("pricing", MARKET, "Pricing down, Market-wide", "?", "+", "-"),
    _down("inventory", FIRM, "Inventory down, Firm-specific", "-", "0", "?"),
    _down("inventory", MARKET, "Inventory down, Market-wide", "-", "?", "-"),
    _down("investment", "any", "Investment down, Any", "-", "0", "?"),
    _down("financial_condition", FIRM, "Financial condition down, Firm-specific", "-", "-", "?"),
    _down("financial_condition", MARKET, "Financial condition down, Market-wide", "-", "-", "-"),
    Row(
        "source_acquired",
        "Corporate control: Source acquired, n/a",
        ("corporate_control_acquired",),
        True,
        ("-", "0", "+"),
    ),
    Row(
        ACQUIRES_COMPETITOR,
        "Corporate control: Source acquires a Competitor, n/a",
        (ACQUIRES_COMPETITOR,),
        True,
        ("-", "?", "+"),
    ),
    Row(
        "reporting_integrity",
        "Reporting integrity, n/a",
        ("reporting_integrity",),
        True,
        ("?", "?", "-"),
    ),
    _up("regulation", FIRM, "Regulation up, Firm-specific", "0", "?", "+"),
    _up("regulation", MARKET, "Regulation up, Market-wide", "?", "?", "-"),
    Row("idiosyncratic", "Idiosyncratic, Any", ("idiosyncratic",), True, ("0", "0", "0")),
)
# Shocks no row covers, each on its own.
UNPREDICTED: tuple[str, ...] = tuple(
    shock for shock in SHOCKS if not any(shock in row.shocks for row in SIGN_MATRIX)
)
# The shock terms of a regression: the matrix's rows, then the shocks without a prediction.
TERMS: tuple[str, ...] = (*(row.name for row in SIGN_MATRIX), *UNPREDICTED)
