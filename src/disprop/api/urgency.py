"""How much an update matters to the user now (spec 16.2).

Urgency is defined on Expected impact, which only the Predictive track forecasts: an update whose
Event it has forecast carries that. Until then each update carries a Baseline Urgency, as each range
is a Baseline range: the share of the portfolio's 1-day Baseline range that the update's company can
move, halved for every `HALF_LIFE` until the next session opens, when the market can first react.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

import polars as pl

from disprop.api import models

HALF_LIFE = timedelta(hours=12)


def link_weight(role: models.LinkRole, stated: Mapping[str, Any]) -> float:
    """How strongly a Link ties its firms, from 0 to 1, by the Dependency its filings state
    (`stated` holds its attributes): a customer by the share of revenue it brings or how its
    Supplier ranks it, a supplier by how few others its Customer could turn to, a competitor by
    its prominence."""
    if role == "customer":
        if stated["revenue_share"] is not None:
            return min(1.0, 0.4 + stated["revenue_share"] * 2)
        return {
            "largest_customer": 0.8,
            "significant_customer": 0.6,
            "mentioned": 0.3,
            "not_applicable": 0.3,
        }[stated["supplier_dependency"]]
    if role == "supplier":
        return {
            "sole_source": 1.0,
            "limited_sources": 0.75,
            "one_of_several": 0.45,
            "mentioned": 0.3,
            "not_applicable": 0.3,
        }[stated["customer_dependency"]]
    return 0.6 if stated["prominence"] == "principal" else 0.3


def hours_to_session(sessions: pl.DataFrame, moment: datetime) -> float | None:
    """Hours from the moment until the next session opens, 0 during a session, and None when
    the calendar schedules no later session."""
    open_now = sessions.filter(pl.col("open_at") <= moment, pl.col("close_at") > moment)
    if open_now.height:
        return 0.0
    later = sessions.filter(pl.col("open_at") > moment).sort("open_at")
    if not later.height:
        return None
    opens: datetime = later.item(0, "open_at")
    return (opens - moment) / timedelta(hours=1)


def _discount(hours: float | None) -> float:
    return 0.0 if hours is None else 0.5 ** (hours / (HALF_LIFE / timedelta(hours=1)))


def baseline_urgency(exposure: float, hours: float | None) -> models.Urgency:
    """An update's Baseline Urgency from its company's exposure and the wait for the market."""
    return models.Urgency(
        kind="baseline",
        value=exposure * _discount(hours),
        exposure=exposure,
        hours_to_session=hours,
    )


def impact_urgency(share: float, exposure: float, hours: float | None) -> models.Urgency:
    """A forecast update's Urgency: `share`, how much its Event changes the portfolio's outlook in
    half-widths of its 1-day range, and the wait for the market."""
    return models.Urgency(
        kind="impact", value=share * _discount(hours), exposure=exposure, hours_to_session=hours
    )
