"""Every pipeline step, assembled into the registry the command line runs.

The steps package imports none of its modules itself, so a library module can import one step
module without loading every other, which would import it back before it is defined.
"""

from disprop.forecast import features
from disprop.pipeline import Registry
from disprop.steps import (
    abnormal,
    aliases,
    annual_reports,
    baseline,
    calendar,
    cards,
    classification,
    concentration,
    coverage,
    depositary,
    disclosures,
    events,
    factors,
    figures,
    fundamentals,
    gold_sample,
    industries,
    links,
    listings,
    live,
    masking,
    network,
    networks,
    novelty,
    outcomes,
    prefill,
    prices,
    resolution,
    returns,
    sec,
    securities,
    statements,
    surprises,
    tone,
    universe,
)


def build_registry() -> Registry:
    return Registry(
        [
            *sec.STEPS,
            *live.STEPS,
            *calendar.STEPS,
            *events.STEPS,
            *factors.STEPS,
            *industries.STEPS,
            *concentration.STEPS,
            *listings.STEPS,
            *prices.STEPS,
            *securities.STEPS,
            *returns.STEPS,
            *abnormal.STEPS,
            *universe.STEPS,
            *coverage.STEPS,
            *gold_sample.STEPS,
            *annual_reports.STEPS,
            *aliases.STEPS,
            *depositary.STEPS,
            *disclosures.STEPS,
            *classification.STEPS,
            *figures.STEPS,
            *surprises.STEPS,
            *statements.STEPS,
            *tone.STEPS,
            *novelty.STEPS,
            *cards.STEPS,
            *links.STEPS,
            *masking.STEPS,
            *resolution.STEPS,
            *network.STEPS,
            *baseline.STEPS,
            *networks.STEPS,
            *prefill.STEPS,
            *features.STEPS,
            *outcomes.STEPS,
            *fundamentals.STEPS,
        ]
    )
