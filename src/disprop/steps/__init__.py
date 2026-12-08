"""Every pipeline step, assembled into the registry the command line runs."""

from disprop.pipeline import Registry
from disprop.steps import (
    calendar,
    events,
    factors,
    industries,
    listings,
    prices,
    returns,
    sec,
    securities,
)


def build_registry() -> Registry:
    return Registry(
        [
            *sec.STEPS,
            *calendar.STEPS,
            *events.STEPS,
            *factors.STEPS,
            *industries.STEPS,
            *listings.STEPS,
            *prices.STEPS,
            *securities.STEPS,
            *returns.STEPS,
        ]
    )
