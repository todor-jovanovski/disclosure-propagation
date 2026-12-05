"""Every pipeline step, assembled into the registry the command line runs."""

from disprop.pipeline import Registry
from disprop.steps import calendar, events, listings, sec


def build_registry() -> Registry:
    return Registry([*sec.STEPS, *calendar.STEPS, *events.STEPS, *listings.STEPS])
