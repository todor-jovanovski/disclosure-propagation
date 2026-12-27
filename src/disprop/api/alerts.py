"""What the live system should be looked at for (spec 15, ADR-0019): the pipeline's failures, the
filings its feed missed, its latency, and Calibration groups whose coverage has drifted.

The API's status carries them to the app, and `disprop live check` prints them and fails, so that a
scheduler can mail or restart on it.
"""

import math
from datetime import datetime, timedelta

from disprop.api import models
from disprop.api.forecasts import MIN_RESOLVED, impact_groups
from disprop.api.serving import View

# Polls run every 30 seconds, and the nightly refresh holds them up for half an hour.
SILENT = timedelta(hours=1)
RECENT = timedelta(days=7)
# Release-moment outputs target 15 minutes from acceptance at the 95th percentile (spec 15).
LATENCY_TARGET = timedelta(minutes=15)
MIN_FILINGS = 20
MISSED_SHARE = 0.02
# A group has drifted when its coverage is this far from nominal and by more than chance: beyond
# four standard errors, since many groups are watched and forecasts of one day move together.
DRIFT = 0.05
DRIFT_ERRORS = 4.0


def alerts(view: View, live: models.LiveStatus | None, now: datetime) -> list[str]:
    """The live system's current problems, the most basic first; empty before it has ever run."""
    if live is None:
        return []
    return [
        *_pipeline(live, now),
        *_feed(view, now),
        *_latency(view, now),
        *_drift(view),
    ]


def _pipeline(live: models.LiveStatus, now: datetime) -> list[str]:
    found = []
    if live.polled_at is None or now - live.polled_at > SILENT:
        since = "ever" if live.polled_at is None else f"since {live.polled_at:%Y-%m-%d %H:%M} UTC"
        found.append(f"EDGAR has not been polled {since}")
    if live.error:
        found.append(f"The latest poll failed: {live.error}")
    if live.push_error:
        found.append(f"The latest push reached no device: {live.push_error}")
    return found


def _feed(view: View, now: datetime) -> list[str]:
    """Filings that only EDGAR's daily index showed, which the feed should have."""
    [(filings, missed)] = view.rows(
        """
        SELECT count(*), count(*) FILTER (WHERE via = 'daily_index') FROM live_filings
        WHERE accepted_at > $since AND form IN ('8-K', '6-K')
        """,
        {"since": now - RECENT},
    )
    if filings < MIN_FILINGS or missed / filings <= MISSED_SHARE:
        return []
    return [f"The feed missed {missed} of the past week's {filings} filings"]


def _latency(view: View, now: datetime) -> list[str]:
    """The 95th percentile of the time from acceptance to a filing read and to its forecast."""
    queries = {
        "read": """
            SELECT count(*), quantile_cont(epoch(detected_at - accepted_at), 0.95)
            FROM live_filings WHERE accepted_at > $since AND via = 'feed'
        """,
        "forecast": """
            SELECT count(*), quantile_cont(epoch(made.known_at - filed.accepted_at), 0.95)
            FROM (
                SELECT event_id, min(known_at) AS known_at FROM forecasts
                WHERE live AND moment = 'release' GROUP BY event_id
            ) AS made JOIN event_disclosures AS filed ON filed.accession = made.event_id
            WHERE filed.accepted_at > $since
        """,
    }
    found = []
    for what, query in queries.items():
        [(count, seconds)] = view.rows(query, {"since": now - RECENT})
        if count >= MIN_FILINGS and seconds > LATENCY_TARGET.total_seconds():
            found.append(
                f"One filing in twenty takes more than {seconds / 60:.0f} minutes to be {what}, "
                f"against a target of {LATENCY_TARGET.total_seconds() / 60:.0f}"
            )
    return found


def _drift(view: View) -> list[str]:
    found = []
    for group in impact_groups(view):
        if group.coverage is None or group.ranges < 4 * MIN_RESOLVED:
            continue
        gap = group.coverage - group.nominal
        error = math.sqrt(group.nominal * (1 - group.nominal) / group.ranges)
        if abs(gap) > DRIFT + 1e-9 and abs(gap) > DRIFT_ERRORS * error:
            found.append(
                f"{group.nominal:.0%} ranges of {group.outcome.replace('_', ' ')} held "
                f"{group.coverage:.0%} of the time over the past year ({group.group})"
            )
    return found
