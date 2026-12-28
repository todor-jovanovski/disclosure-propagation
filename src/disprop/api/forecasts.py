"""The Predictive track's part of the API's answers (spec 12, 16.1): forecasts with their Track
record, the week's portfolio range with its forecast releases, and Hidden exposure.

A forecast is known when it was made and its outcome when resolved, so a replay shows what the
model said by its moment and how its earlier ranges had held by then. Until the track has forecast
anything, the Track record is the Baseline ranges' and the exposure what each linked company can
move, without a direction.
"""

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any

import numpy as np
import polars as pl

from disprop.api import models
from disprop.api.serving import View
from disprop.forecast.portfolio import Affected, ErrorPool, impact_draws

# A Calibration group with fewer resolved forecasts says nothing about its coverage.
MIN_RESOLVED = 50
# The Track record and the errors a portfolio's range resamples cover this much of the past.
PAST_YEAR = timedelta(days=365)
ERRORS_SPAN = timedelta(days=1096)
MIN_ERROR_SESSIONS = 60
DRAWS = 2_000
# An 80% range of a normal return reaches this many standard deviations either way.
NORMAL_80 = 1.2816
# Events stay open on the exposure screen while their Drift is forecast.
OPEN_EVENT = timedelta(days=30)
DRIVERS = 6
SIZE_NAMES = {
    0: "Size unknown",
    1: "Smaller companies",
    2: "Mid-sized companies",
    3: "Larger companies",
}
# The parts of the Impact ranges' Track record: what each splits by, and its values' names.
_PARTS: dict[str, dict[object, str]] = {
    "'all'": {"all": "All forecasts"},
    "role": {
        "source": "The company itself",
        "supplier": "Suppliers",
        "customer": "Customers",
        "competitor": "Competitors",
    },
    "size_group": {**SIZE_NAMES},
    "vix_tercile": {1: "Calm markets", 2: "Ordinary markets", 3: "Tense markets"},
    "event_class": {"earnings": "Results", "material": "Other disclosures"},
}
_OUTCOME_DAYS = {"source_reaction": 1, "transfer": 1, "drift_5": 5, "drift_20": 20}

_FORECAST_COLUMNS = """
    event_id, source_cik, cik, role, moment, outcome, known_at, session, resolved_at, expected,
    lower_80, upper_80, lower_95, upper_95, vix_tercile, event_class, size_group, drivers, model,
    CASE WHEN resolved_at <= $moment THEN realized END AS realized
"""


def has_forecasts(view: View) -> bool:
    rows = view.rows("SELECT 1 FROM forecasts WHERE known_at <= $moment LIMIT 1", _at(view))
    return bool(rows)


def _at(view: View) -> dict[str, Any]:
    return {"moment": view.moment}


def event_forecasts(view: View, event_ids: Sequence[str]) -> pl.DataFrame:
    """The forecasts made by the moment for some Events."""
    return view.frame(
        f"""
        SELECT {_FORECAST_COLUMNS} FROM forecasts
        WHERE event_id IN (SELECT unnest($events::VARCHAR[])) AND known_at <= $moment
        ORDER BY known_at, outcome
        """,
        {**_at(view), "events": list(event_ids)},
    )


def _group_records(view: View, forecasts: pl.DataFrame) -> dict[tuple, tuple[int, int]]:
    """For each Calibration group among the forecasts, how many of its forecasts have resolved by
    the moment and how many of their 80% ranges held."""
    if forecasts.is_empty():
        return {}
    rows = view.rows(
        """
        SELECT outcome, moment, role, vix_tercile, event_class, size_group, count(*),
            count(*) FILTER (WHERE realized BETWEEN lower_80 AND upper_80)
        FROM forecasts
        WHERE resolved_at <= $moment AND resolved_at > $since AND realized IS NOT NULL
            AND known_at < resolved_at AND outcome IN (SELECT unnest($outcomes::VARCHAR[]))
        GROUP BY ALL
        """,
        {
            **_at(view),
            "since": view.moment - PAST_YEAR,
            "outcomes": forecasts.get_column("outcome").unique().to_list(),
        },
    )
    return {tuple(row[:6]): (row[6], row[7]) for row in rows}


def shaped(view: View, forecasts: pl.DataFrame) -> dict[tuple[str, int, str], list]:
    """Forecasts as the API states them, by Event, firm and role."""
    records = _group_records(view, forecasts)
    found: dict[tuple[str, int, str], list[models.Forecast]] = defaultdict(list)
    for row in forecasts.iter_rows(named=True):
        group = tuple(
            row[name]
            for name in ("outcome", "moment", "role", "vix_tercile", "event_class", "size_group")
        )
        resolved, held = records.get(group, (0, 0))
        found[row["event_id"], row["cik"], row["role"]].append(
            models.Forecast(
                moment=row["moment"],
                outcome=row["outcome"],
                made_at=row["known_at"],
                session=row["session"],
                resolves_at=row["resolved_at"],
                **{
                    name: row[name]
                    for name in ("expected", "lower_80", "upper_80", "lower_95", "upper_95")
                },
                drivers=[
                    models.Driver(
                        feature=driver["feature"],
                        group=driver["group"],
                        value=driver["value"],
                        impact=driver["median"],
                        width=driver["width"],
                    )
                    for driver in row["drivers"][:DRIVERS]
                ],
                realized=row["realized"],
                group_forecasts=resolved,
                group_coverage=held / resolved if resolved >= MIN_RESOLVED else None,
                model=row["model"],
            )
        )
    return found


def _coverage(ranges: int, covered: int) -> float | None:
    return covered / ranges if ranges >= MIN_RESOLVED else None


def baseline_record(view: View, size_group: int | None = None) -> list[models.Coverage]:
    """The Baseline ranges' coverage over the year to the moment, over all companies and by size,
    or for one size tercile alone."""
    if view.session is None:
        return []
    rows = view.rows(
        """
        SELECT horizon, coverage, size_group, sum(ranges)::BIGINT, sum(covered)::BIGINT
        FROM baseline_coverage WHERE resolved <= $session AND resolved > $since
        GROUP BY ALL ORDER BY horizon, coverage, size_group
        """,
        {"session": view.session, "since": view.session - PAST_YEAR},
    )
    totals: dict[tuple[int, float], list[int]] = defaultdict(lambda: [0, 0])
    parts = []
    for horizon, nominal, size, ranges, covered in rows:
        totals[horizon, nominal][0] += ranges
        totals[horizon, nominal][1] += covered
        if size_group in (None, size) and size:
            parts.append((horizon, nominal, SIZE_NAMES[size], ranges, covered))
    if size_group is None:
        parts = [
            *(
                (*key, "All companies", ranges, covered)
                for key, (ranges, covered) in totals.items()
            ),
            *parts,
        ]
    return [
        models.Coverage(
            kind="baseline",
            outcome="return",
            horizon_days=horizon,
            nominal=nominal,
            group=name,
            ranges=ranges,
            coverage=_coverage(ranges, covered),
        )
        for horizon, nominal, name, ranges, covered in parts
    ]


def _baseline_history(view: View) -> list[models.CoveragePoint]:
    """The 1-day 80% range's coverage over the year to each month's end."""
    rows = view.rows(
        """
        WITH months AS (
            SELECT date_trunc('month', resolved)::DATE AS month, sum(ranges) AS ranges,
                sum(covered) AS covered
            FROM baseline_coverage
            WHERE horizon = 1 AND coverage = 0.8 AND resolved <= $session GROUP BY 1
        ), years AS (
            SELECT month, sum(covered) OVER past / sum(ranges) OVER past AS held,
                count(*) OVER past AS months
            FROM months WINDOW past AS (ORDER BY month ROWS 11 PRECEDING)
        )
        SELECT last_day(month), held FROM years WHERE months = 12 ORDER BY month
        """,
        {"session": view.session},
    )
    return [models.CoveragePoint(month=month, coverage=held) for month, held in rows]


def impact_groups(view: View) -> list[models.Coverage]:
    """The Impact ranges' coverage over the year to the moment: each outcome over all forecasts,
    then by role, size, market regime and Event class."""
    result = []
    for part, names in _PARTS.items():
        rows = view.rows(
            f"""
            SELECT outcome, {part} AS part, nominal, count(*),
                count(*) FILTER (WHERE CASE nominal WHEN 0.8
                    THEN realized BETWEEN lower_80 AND upper_80
                    ELSE realized BETWEEN lower_95 AND upper_95 END)
            FROM forecasts, (VALUES (0.8), (0.95)) AS levels(nominal)
            WHERE resolved_at <= $moment AND resolved_at > $since AND realized IS NOT NULL
                AND moment <> 'pre_event'
            GROUP BY ALL ORDER BY outcome, part, nominal
            """,
            {**_at(view), "since": view.moment - PAST_YEAR},
        )
        result += [
            models.Coverage(
                kind="impact",
                outcome=outcome,
                horizon_days=_OUTCOME_DAYS[outcome],
                nominal=float(nominal),
                group=names[value],
                ranges=ranges,
                coverage=_coverage(ranges, covered),
            )
            for outcome, value, nominal, ranges, covered in rows
            if value in names
        ]
    return result


def _impact_history(view: View) -> list[models.CoveragePoint]:
    rows = view.rows(
        """
        WITH months AS (
            SELECT date_trunc('month', resolved_at)::DATE AS month, count(*) AS ranges,
                count(*) FILTER (WHERE realized BETWEEN lower_80 AND upper_80) AS covered
            FROM forecasts
            WHERE outcome = 'transfer' AND moment = 'release' AND realized IS NOT NULL
                AND resolved_at <= $moment GROUP BY 1
        ), years AS (
            SELECT month, sum(covered) OVER past / sum(ranges) OVER past AS held,
                count(*) OVER past AS months
            FROM months WINDOW past AS (ORDER BY month ROWS 11 PRECEDING)
        )
        SELECT last_day(month), held FROM years WHERE months = 12 ORDER BY month
        """,
        _at(view),
    )
    return [models.CoveragePoint(month=month, coverage=held) for month, held in rows]


def track_record(view: View) -> models.TrackRecord:
    """The coverage of the ranges the app shows, up to the moment."""
    impact = has_forecasts(view)
    groups = impact_groups(view) if impact else baseline_record(view)
    [(logged, resolved)] = view.rows(
        """
        SELECT count(*) FILTER (WHERE live),
            count(*) FILTER (WHERE live AND resolved_at <= $moment AND realized IS NOT NULL)
        FROM forecasts WHERE known_at <= $moment
        """,
        _at(view),
    )
    return models.TrackRecord(
        as_of=view.moment,
        kind="impact" if impact else "baseline",
        groups=groups,
        history=_impact_history(view) if impact else _baseline_history(view),
        logged=logged,
        resolved=resolved,
        note=None if groups else "no range has resolved by this moment",
    )


def _errors(view: View, tercile: int | None) -> tuple[ErrorPool, int] | None:
    """The Release forecasts' standardized errors resolved by the moment, by Day 0, of sessions in
    the VIX tercile where enough are, with how many sessions there are."""
    found = view.frame(
        """
        SELECT session, vix_tercile, role = 'source' AS own,
            (realized - expected) / ((upper_80 - lower_80) / 2) AS error
        FROM forecasts
        WHERE moment = 'release' AND realized IS NOT NULL AND upper_80 > lower_80
            AND resolved_at <= $moment AND resolved_at > $since
        ORDER BY session, event_id, cik, role
        """,
        {**_at(view), "since": view.moment - ERRORS_SPAN},
    )
    alike = found.filter(pl.col("vix_tercile") == tercile)
    if alike.get_column("session").n_unique() >= MIN_ERROR_SESSIONS:
        found = alike
    sessions = found.get_column("session").n_unique()
    if sessions < MIN_ERROR_SESSIONS:
        return None
    groups = found.get_column("session").rank("dense").to_numpy().astype(np.int64) - 1
    kinds = np.where(found.get_column("own").to_numpy(), 0, 1)
    return ErrorPool.of(groups, kinds, found.get_column("error").to_numpy()), sessions


def _firm_days(forecasts: pl.DataFrame, weights: Mapping[int, float]) -> pl.DataFrame:
    """The holdings each session's Events reach, once each: by its own Event where it has one, else
    by the mean of its Transfer forecasts (`portfolio_coverage.firm_days`)."""
    return (
        forecasts.filter(pl.col("cik").is_in(list(weights)))
        .with_columns(
            (pl.col("role") != "source").cast(pl.Int8).alias("kind"),
            pl.col("cik")
            .replace_strict(weights, default=0.0, return_dtype=pl.Float64)
            .alias("weight"),
        )
        .group_by("session", "cik", "kind")
        .agg(
            pl.col("expected").mean(),
            ((pl.col("upper_80") - pl.col("lower_80")) / 2).mean().alias("half"),
            pl.col("weight").first(),
            pl.col("vix_tercile").first(),
        )
        .sort("session", "cik", "kind")
        .unique(["session", "cik"], keep="first", maintain_order=True)
    )


def week_ranges(
    view: View,
    weights: Mapping[int, float],
    baseline: Sequence[models.Range],
    forecasts: pl.DataFrame,
) -> list[models.Range]:
    """The portfolio's ranges over the coming sessions with the forecast releases in them: draws of
    its ordinary days' return, from the Baseline range, plus for every Day 0 a past day's errors
    around the forecasts (spec 12). The Baseline ranges as they are where nothing is forecast."""
    reached = _firm_days(forecasts, weights)
    base = next((one for one in baseline if one.coverage == 0.8), None)
    if reached.is_empty() or base is None:
        return list(baseline)
    pool = _errors(view, reached.item(0, "vix_tercile"))
    if pool is None:
        return list(baseline)
    errors, sessions = pool
    generator = np.random.default_rng(int(view.moment.timestamp()))
    total = generator.normal(0, base.upper / NORMAL_80, DRAWS)
    for _, day in reached.group_by("session", maintain_order=True):
        affected = Affected(
            *(day.get_column(name).to_numpy() for name in ("weight", "expected", "half", "kind"))
        )
        total += impact_draws(affected, errors, generator.integers(sessions, size=DRAWS), generator)
    expected = float(np.median(total))
    return [
        models.Range(
            kind="impact",
            horizon_days=one.horizon_days,
            coverage=one.coverage,
            lower=float(np.quantile(total, (1 - one.coverage) / 2)),
            upper=float(np.quantile(total, (1 + one.coverage) / 2)),
            expected=expected,
        )
        for one in baseline
    ]


def week_forecasts(view: View, last: date) -> pl.DataFrame:
    """The latest forecasts made by the moment for releases whose Day 0 is still to come, through
    a session: at the Release moment where the release is out, else at Pre-event."""
    today = view.moment
    found = view.frame(
        f"""
        SELECT {_FORECAST_COLUMNS} FROM forecasts
        WHERE known_at <= $moment AND resolved_at > $moment AND session <= $last
            AND moment IN ('pre_event', 'release')
        """,
        {"moment": today, "last": last},
    )
    return found.sort("known_at").unique(
        ["event_id", "cik", "role", "outcome"], keep="last", maintain_order=True
    )


def portfolio_impacts(forecasts: pl.DataFrame, weights: Mapping[int, float]) -> dict[int, float]:
    """The Expected impact of each Source's releases on the portfolio: its holdings' forecast
    outcomes, weighted."""
    reached = effects_on(forecasts, weights)
    return {
        int(cik): float(value)
        for cik, value in reached.group_by("source_cik")
        .agg((pl.col("expected") * pl.col("weight")).sum())
        .iter_rows()
    }


def effects_on(forecasts: pl.DataFrame, weights: Mapping[int, float]) -> pl.DataFrame:
    """Each Event's effect on each holding, one per Event and firm however many roles it has."""
    return (
        forecasts.filter(pl.col("cik").is_in(list(weights)))
        .group_by("source_cik", "event_id", "cik")
        .agg(
            pl.col("expected").mean(),
            ((pl.col("upper_80") - pl.col("lower_80")) / 2).mean().alias("half"),
        )
        .with_columns(
            pl.col("cik")
            .replace_strict(weights, default=0.0, return_dtype=pl.Float64)
            .alias("weight")
        )
    )


def open_effects(view: View, weights: Mapping[int, float]) -> pl.DataFrame:
    """The latest forecast effect of each open Event of a company not held on each holding
    (`source_cik`, `event_id`, `cik`, `expected`, `half`, `weight`), while its outcome, Transfer or
    the 5-session Drift after it, is still to come."""
    found = view.frame(
        f"""
        SELECT {_FORECAST_COLUMNS} FROM forecasts
        WHERE known_at <= $moment AND known_at > $since AND resolved_at > $moment
            AND outcome IN ('transfer', 'drift_5')
            AND cik IN (SELECT unnest($ciks::BIGINT[]))
        """,
        {**_at(view), "since": view.moment - OPEN_EVENT, "ciks": list(weights)},
    )
    latest = found.sort("known_at").unique(
        ["event_id", "cik", "role"], keep="last", maintain_order=True
    )
    return effects_on(latest.filter(~pl.col("source_cik").is_in(list(weights))), weights)


def channel_effects(view: View, effects: pl.DataFrame) -> list[models.ExposureChannel]:
    """The open effects split over the Channels of their Events' Shock statements, evenly over the
    statements, favorable and unfavorable ones apart."""
    if effects.is_empty():
        return []
    by_event = effects.group_by("event_id").agg(
        (pl.col("expected") * pl.col("weight")).sum().alias("effect")
    )
    channels = view.frame(
        """
        SELECT accession AS event_id, channel, count(*) AS statements FROM statements
        WHERE accession IN (SELECT unnest($events::VARCHAR[])) AND accepted_at <= $moment
        GROUP BY ALL
        """,
        {**_at(view), "events": by_event.get_column("event_id").to_list()},
    )
    split = (
        channels.with_columns(
            (pl.col("statements") / pl.col("statements").sum().over("event_id")).alias("share")
        )
        .join(by_event, on="event_id")
        .with_columns((pl.col("share") * pl.col("effect")).alias("part"))
        .group_by("channel")
        .agg(
            pl.col("part").filter(pl.col("part") > 0).sum().alias("favorable"),
            pl.col("part").filter(pl.col("part") < 0).sum().alias("unfavorable"),
        )
        .sort((pl.col("favorable") - pl.col("unfavorable")), "channel", descending=[True, False])
    )
    return [models.ExposureChannel(**row) for row in split.iter_rows(named=True)]


def impact_share(effect: float, half: float, portfolio_half: float) -> float:
    """How much an Event changes the portfolio's outlook, in half-widths of its 1-day range: the
    size of its Expected impact, or a quarter of the width it adds if that is more."""
    if portfolio_half <= 0:
        return 0.0
    added = math.sqrt(portfolio_half**2 + half**2) - portfolio_half
    return max(abs(effect), added / 4) / portfolio_half
