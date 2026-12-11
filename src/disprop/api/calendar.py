"""Upcoming Earnings Events estimated from each firm's reporting history: the fallback until a
calendar feed supplies the dates (ADR-0019), which the app labels as estimated."""

from collections.abc import Sequence
from datetime import date, timedelta

# A firm reports each quarter on about the same weekday as a year before.
YEAR = timedelta(weeks=52)
QUARTER = timedelta(days=91)
# Releases this close to the latest belong to its quarter, such as a preliminary and a scheduled
# one; a release this late is still expected any day.
SAME_QUARTER = timedelta(days=30)
# A firm with no release for this long is not expected to report.
STALE = timedelta(days=400)


def estimate_release(release_dates: Sequence[date], today: date) -> date | None:
    """The date of a firm's next earnings release from the dates of its past ones.

    Each release of the year up to the latest, moved on 52 weeks, is a candidate once it falls
    past the latest release's quarter; with less than a year of history, the latest release moved
    on by whole quarters. The estimate is the first candidate not before today, or today when an
    earlier one has passed by less than a month without a release.
    """
    known = [day for day in release_dates if day <= today]
    if not known or today - max(known) > STALE:
        return None
    latest = max(known)
    year = [day for day in known if day > latest - YEAR - SAME_QUARTER]
    if latest - min(year) < YEAR - SAME_QUARTER:
        candidates = [latest + QUARTER * count for count in range(1, 5)]
    else:
        candidates = sorted(day + YEAR for day in year if day + YEAR > latest + SAME_QUARTER)
    for candidate in candidates:
        if candidate >= today:
            return candidate
        if today - candidate <= SAME_QUARTER:
            return today
    return None
