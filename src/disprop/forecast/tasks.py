"""What the Predictive track forecasts: outcomes at Prediction moments (spec 4.4).

A task is one outcome forecast at one Prediction moment. Its forecasts are dated by the session
they are made for: Day 0 before the reaction, or, at Post-reaction, the last session of the
Announcement window, after whose close Drift starts. An outcome is resolved at the close of the last
session it spans.
"""

from dataclasses import dataclass
from enum import StrEnum


class Moment(StrEnum):
    """The Prediction moments in order, each knowing more than the one before it."""

    PRE_EVENT = "pre_event"
    RELEASE = "release"
    POST_REACTION = "post_reaction"


SOURCE_ROLE = "source"
TARGET_ROLES = ("supplier", "customer", "competitor")


@dataclass(frozen=True)
class ForecastTask:
    moment: Moment
    # source_reaction, transfer, drift_5 or drift_20.
    outcome: str
    # The `outcomes` table's column that measures it.
    column: str
    # Sessions the outcome spans, beyond the Announcement window for Drift: the days over which
    # the errors of daily forecasts overlap.
    horizon: int
    roles: tuple[str, ...] = TARGET_ROLES

    @property
    def name(self) -> str:
        return f"{self.moment}-{self.outcome}"

    @property
    def firm(self) -> str:
        """Whose outcome it is, as the feature columns name the firm: source or target."""
        return "source" if self.roles == (SOURCE_ROLE,) else "target"


def _reaction(moment: Moment) -> ForecastTask:
    return ForecastTask(moment, "source_reaction", "announcement_car", 1, (SOURCE_ROLE,))


def _transfer(moment: Moment) -> ForecastTask:
    return ForecastTask(moment, "transfer", "announcement_car", 1)


def _drift(horizon: int) -> ForecastTask:
    return ForecastTask(Moment.POST_REACTION, f"drift_{horizon}", f"drift_{horizon}", horizon)


# The thesis's primary claim concerns Transfer (ADR-0001), so its forecast at the Release moment
# comes first: it is computed first, and a comparison of forecasters is decided on it.
PRIMARY = _transfer(Moment.RELEASE)
TASKS: tuple[ForecastTask, ...] = (
    PRIMARY,
    _reaction(Moment.RELEASE),
    _drift(5),
    _drift(20),
    _transfer(Moment.PRE_EVENT),
    _reaction(Moment.PRE_EVENT),
)


def task_named(name: str) -> ForecastTask:
    return next(task for task in TASKS if task.name == name)
