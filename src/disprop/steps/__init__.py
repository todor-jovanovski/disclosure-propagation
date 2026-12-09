"""Every pipeline step, assembled into the registry the command line runs."""

from disprop.pipeline import Registry
from disprop.steps import (
    abnormal,
    aliases,
    annual_reports,
    baseline,
    calendar,
    coverage,
    depositary,
    disclosures,
    events,
    factors,
    industries,
    links,
    listings,
    network,
    networks,
    prices,
    resolution,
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
            *depositary.STEPS,
            *disclosures.STEPS,
            *links.STEPS,
            *resolution.STEPS,
            *network.STEPS,
            *baseline.STEPS,
            *networks.STEPS,
        ]
    )
