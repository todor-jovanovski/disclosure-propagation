"""Every pipeline step, assembled into the registry the command line runs."""

from disprop.pipeline import Registry
from disprop.steps import (
    abnormal,
    aliases,
    annual_reports,
    calendar,
    coverage,
    events,
    factors,
    industries,
    listings,
    prices,
    returns,
    sec,
    securities,
    universe,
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
            *abnormal.STEPS,
            *universe.STEPS,
            *coverage.STEPS,
            *annual_reports.STEPS,
            *aliases.STEPS,
        ]
    )
