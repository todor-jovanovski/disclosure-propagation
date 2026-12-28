"""The forecasts the app shows (spec 12, 15, 16.1; ADR-0019).

`impact_forecasts` gives the main forecaster's walk-forward forecasts the shape the API serves: each
with when it could have been made, its Expected impact and ranges, what moved it, and, once known,
its outcome. So a replay of a past moment shows what the evaluated model said then, and the Track
record of a Calibration group is counted from the same rows.

`product_models` is that forecaster fitted once more for the time after the evaluation, on
everything resolved by a training day, with the scores its ranges are calibrated by. A new training
day is a new model version; the models of the old one stay. `live_forecasts` forecasts the Events
of the live corpus with the latest version, updating the ranges online from its own resolved
forecasts, and each forecast is appended to the Prospective forecast log before its outcome exists
(`prospective`).

A forecast is made once its inputs are: at the Event's first acceptance at the Release moment, four
hours after the Announcement window's last close at Post-reaction, when the day's company features
are known, and at Pre-event when the last session's before the release are. A live Pre-event
forecast is made for a release that is expected (`disprop.forecast.expected`).

All of it reads outcomes, so it waits for the Pre-registration tag, and the product's models, which
are trained past the Final holdout's start, for the tag that opens it.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import numpy as np
import polars as pl

from disprop import checks
from disprop.forecast.attributions import attributions
from disprop.forecast.conformal import (
    MIN_GROUP_SCORES,
    AdaptiveLevel,
    conformity_scores,
    rearrange,
)
from disprop.forecast.content import content_partition
from disprop.forecast.expected import as_happened, expected_releases
from disprop.forecast.features import event_features
from disprop.forecast.forecasters import FEATURES, Trial
from disprop.forecast.forecasts import Run, periods
from disprop.forecast.models import LEVELS, BoostedQuantiles
from disprop.forecast.pair_features import MENTION_COLUMNS, features_of_pairs
from disprop.forecast.past_outcomes import past_inputs, past_outcomes
from disprop.forecast.rows import (
    ROW_INPUTS,
    ForecastRows,
    Sample,
    content_moment,
    forecast_rows,
    load_rows,
    row_reads,
)
from disprop.forecast.tasks import SOURCE_ROLE, TASKS, ForecastTask, Moment, task_named
from disprop.forecast.walkforward import (
    GROUPS,
    RANGES,
    Fold,
    Period,
    best,
    fitted,
    fold_of,
    tune,
    units_of_return,
    vix_terciles,
)
from disprop.outcomes import MIN_PRICE
from disprop.pairs import PAIRS_SCHEMA, event_pairs
from disprop.pipeline import Context, Step
from disprop.preregistration import require_frozen, require_opened
from disprop.steps.events import EVENTS_SCHEMA
from disprop.steps.network import open_periods
from disprop.steps.outcomes import every_event

# When a session's company features are known: after-hours trading ends four hours after the close.
SETTLED = timedelta(hours=4)
SHOWN = (0.8, 0.95)
DRIVER = pl.Struct(
    {
        "feature": pl.String(),
        "group": pl.String(),
        "value": pl.Float64(),
        "median": pl.Float64(),
        "width": pl.Float64(),
    }
)

IMPACT_FORECASTS_SCHEMA: dict[str, pl.DataType] = {
    "event_id": pl.String(),
    "source_cik": pl.Int64(),
    # The firm whose outcome is forecast: the Source, or a Target.
    "cik": pl.Int64(),
    "role": pl.String(),
    "moment": pl.String(),
    "outcome": pl.String(),
    # When the forecast was made, or could have been.
    "known_at": pl.Datetime("us", "UTC"),
    # The session it is made for, and the close at which its outcome is known.
    "session": pl.Date(),
    "resolved_at": pl.Datetime("us", "UTC"),
    # The Expected impact and the Impact ranges, in returns.
    "expected": pl.Float64(),
    **{
        f"{end}_{round(coverage * 100)}": pl.Float64()
        for coverage in SHOWN
        for end in ("lower", "upper")
    },
    # Its Calibration group, with the role.
    "vix_tercile": pl.Int8(),
    "event_class": pl.String(),
    "size_group": pl.Int8(),
    # The outcome, null until it is known.
    "realized": pl.Float64(),
    # The features that move the Expected impact most, in returns.
    "drivers": pl.List(DRIVER),
    "model": pl.String(),
}


def served(
    task: ForecastTask,
    forecasts: pl.DataFrame,
    explained: pl.DataFrame,
    events: pl.DataFrame,
    sessions: pl.DataFrame,
    model: str,
) -> pl.DataFrame:
    """Forecasts of one task in the shape the API serves.

    `forecasts` holds the `forecasts` columns, `explained` their attributions, `events` each
    Event's `event_id`, `cik` and `first_accepted_at`, and `sessions` the calendar.
    """
    closes = sessions.sort("session").select(
        pl.int_range(pl.len(), dtype=pl.Int64).alias("ordinal"), "session", "open_at", "close_at"
    )
    made = {
        Moment.PRE_EVENT: pl.col("settled_at"),
        Moment.RELEASE: pl.col("first_accepted_at"),
        Moment.POST_REACTION: pl.col("close_at") + SETTLED,
    }[task.moment]
    settled = closes.select((pl.col("close_at") + SETTLED).alias("settled_at"))
    return (
        forecasts.join(
            events.select("event_id", pl.col("cik").alias("source_cik"), "first_accepted_at"),
            on="event_id",
        )
        .join(closes.drop("ordinal"), on="session")
        # The Event's cutoff, before which its forecasts' inputs were known.
        .with_columns(pl.min_horizontal("first_accepted_at", "open_at").alias("_cutoff"))
        .sort("_cutoff")
        .join_asof(settled, left_on="_cutoff", right_on="settled_at", allow_exact_matches=False)
        .join(
            closes.select(
                pl.col("ordinal").alias("resolved"), pl.col("close_at").alias("resolved_at")
            ),
            on="resolved",
        )
        .join(
            explained.select("event_id", "cik", "role", pl.col("top").alias("drivers")),
            on=["event_id", "cik", "role"],
            how="left",
        )
        .with_columns(
            pl.lit(str(task.moment)).alias("moment"),
            pl.lit(task.outcome).alias("outcome_name"),
            made.alias("known_at"),
            pl.col("q50").alias("expected"),
            pl.col("outcome").alias("realized"),
            pl.col("drivers").fill_null(pl.lit([], pl.List(DRIVER))),
            pl.lit(model).alias("model"),
        )
        .drop("outcome")
        .rename({"outcome_name": "outcome"})
        .select(IMPACT_FORECASTS_SCHEMA.keys())
        .cast(pl.Schema(IMPACT_FORECASTS_SCHEMA))
        .sort("known_at", "event_id", "cik", "role")
    )


def _impact_forecasts(context: Context, partition: str) -> pl.DataFrame:
    require_frozen()
    tables, run = context.tables, Run.of(partition)
    return served(
        run.task,
        tables.read("forecasts", [partition]),
        tables.read("forecast_attributions", [partition]),
        tables.read("events", [run.corpus]),
        tables.read("sessions"),
        f"walk-forward {run.period.name}",
    )


def impact_partitions(context: Context) -> list[str]:
    return [
        Run(context.settings.corpus, task, period, FEATURES).partition
        for task in TASKS
        for period in periods()
    ]


IMPACT_FORECASTS = Step(
    name="impact_forecasts",
    version="1",
    compute=_impact_forecasts,
    partitions=impact_partitions,
    inputs=("forecasts", "forecast_attributions", "events", "sessions"),
    reads=lambda _, partition: {
        "forecasts": [partition],
        "forecast_attributions": [partition],
        "events": [Run.of(partition).corpus],
    },
    checks=(
        checks.schema(IMPACT_FORECASTS_SCHEMA),
        checks.not_null("event_id", "cik", "role", "known_at", "expected", "resolved_at"),
        checks.unique("event_id", "cik", "role"),
        # An outcome is never known when its forecast is made.
        checks.knowledge_before("known_at", "resolved_at"),
    ),
)

PRODUCT_MODELS_SCHEMA: dict[str, pl.DataType] = {
    "task": pl.String(),
    "trained_on": pl.Date(),
    # booster, scores or setting, with the quantile level, the range or the setting's name.
    "part": pl.String(),
    "name": pl.String(),
    "group": pl.String(),
    "payload": pl.String(),
}


@dataclass(frozen=True)
class ProductModel:
    """A forecaster ready for new Events: its boosters, its names, and what calibrates it."""

    task: ForecastTask
    trained_on: date
    names: list[str]
    boosters: BoostedQuantiles
    # The unit of a firm whose volatility is unknown, and the breakpoints of the VIX terciles.
    median_volatility: float
    vix_breakpoints: tuple[float, float]
    # Each range's calibration scores by Calibration group, with the pooled ones under "".
    scores: Mapping[float, Mapping[str, np.ndarray]]

    @property
    def version(self) -> str:
        return f"{self.trained_on.isoformat()}"

    def rows(self) -> list[dict[str, object]]:
        base = {"task": self.task.name, "trained_on": self.trained_on, "group": None}
        settings = {
            "names": self.names,
            "median_volatility": self.median_volatility,
            "vix_breakpoints": self.vix_breakpoints,
        }
        return [
            *(
                {**base, "part": "booster", "name": str(level), "payload": one.model_to_string()}
                for level, one in zip(LEVELS, self.boosters.boosters, strict=True)
            ),
            *(
                {**base, "part": "scores", "name": str(coverage), "group": group,
                 "payload": json.dumps(values.tolist())}
                for coverage, groups in self.scores.items()
                for group, values in groups.items()
            ),
            *(
                {**base, "part": "setting", "name": name, "payload": json.dumps(value)}
                for name, value in settings.items()
            ),
        ]  # fmt: skip

    @classmethod
    def of(cls, frame: pl.DataFrame) -> "ProductModel":
        import lightgbm

        parts: dict[str, dict[str, str]] = {"booster": {}, "setting": {}}
        scores: dict[float, dict[str, np.ndarray]] = {}
        for row in frame.iter_rows(named=True):
            if row["part"] == "scores":
                groups = scores.setdefault(float(row["name"]), {})
                groups[row["group"]] = np.asarray(json.loads(row["payload"]))
            else:
                parts[row["part"]][row["name"]] = row["payload"]
        boosters = BoostedQuantiles()
        boosters.boosters = [
            lightgbm.Booster(model_str=parts["booster"][str(level)]) for level in LEVELS
        ]
        settings = {name: json.loads(value) for name, value in parts["setting"].items()}
        low, high = settings["vix_breakpoints"]
        return cls(
            task_named(frame.item(0, "task")),
            frame.item(0, "trained_on"),
            settings["names"],
            boosters,
            settings["median_volatility"],
            (low, high),
            scores,
        )


def group_key(values: tuple[Any, ...]) -> str:
    return "|".join(str(value) for value in values)


def train(rows: ForecastRows, trained_on: date) -> ProductModel | None:
    """The main forecaster fitted for the time after `trained_on`, on the rows resolved by then:
    tuned on the last fitted year and calibrated on the last 12 months, as in a walk-forward
    fold whose test period starts that day; None without three years of rows."""
    past = rows.frame.with_row_index("_row").filter(pl.col("session") < trained_on)
    if past.is_empty():
        return None
    kept = slice(0, past.height)
    known = ForecastRows(
        rows.task, rows.frame[kept], rows.names, rows.groups, rows.features[kept], rows.extras
    )
    fold = _open_fold(known, trained_on)
    if fold is None:
        return None
    results = tune(FEATURES, known, fold)
    chosen = results[best(results)]
    trial: Trial = chosen.trial
    _, model = fitted(FEATURES, trial, chosen.settled, known.features, known, fold)
    assert isinstance(model, BoostedQuantiles)
    units = units_of_return(known.volatility, fold.fit)
    frame = known.frame
    vix, ordinal = frame["vix"].to_numpy(), frame["ordinal"].to_numpy()
    terciles = vix_terciles(vix, ordinal, fold.fit)
    _, firsts = np.unique(ordinal[fold.fit], return_index=True)
    low, high = np.quantile(vix[fold.fit][firsts], [1 / 3, 2 / 3])
    quantiles = rearrange(model.predict(known.features[fold.calibration]))
    keys = [
        group_key(row)
        for row in frame.with_columns(pl.Series("vix_tercile", terciles))[fold.calibration]
        .select(GROUPS)
        .iter_rows()
    ]
    outcomes = (known.outcomes / units)[fold.calibration]
    scores = {}
    for coverage in SHOWN:
        below, above = RANGES[coverage]
        found = conformity_scores(
            outcomes, quantiles[:, LEVELS.index(below)], quantiles[:, LEVELS.index(above)]
        )
        groups = np.array(keys)
        scores[coverage] = {
            "": np.sort(found),
            **{key: np.sort(found[groups == key]) for key in sorted(set(keys))},
        }
    volatility = known.volatility[fold.fit]
    return ProductModel(
        rows.task,
        trained_on,
        rows.names,
        model,
        float(np.median(volatility[volatility > 0])),
        (float(low), float(high)),
        scores,
    )


def _open_fold(rows: ForecastRows, start: date) -> Fold | None:
    """The fold of a test period that starts at `start` and holds no row yet."""
    sessions = [*rows.frame.get_column("session").to_list(), start]
    ordinal = rows.frame.get_column("ordinal").to_numpy()
    # A row of the first session to come, which only marks where the training period ends.
    return fold_of(Period("live", start), sessions, np.append(ordinal, ordinal[-1] + 1))


@dataclass
class _Adapted:
    """The online calibration of a model's ranges, brought up to date by its resolved forecasts."""

    model: ProductModel
    levels: dict[tuple[float, str], AdaptiveLevel]

    def widening(self, coverage: float, group: str) -> float:
        return self._level(coverage, group).widening()

    def learn(self, coverage: float, group: str, score: float) -> None:
        self._level(coverage, group).update(score)

    def _level(self, coverage: float, group: str) -> AdaptiveLevel:
        key = (coverage, group)
        if key not in self.levels:
            groups = self.model.scores[coverage]
            own = groups.get(group)
            if own is None or len(own) < MIN_GROUP_SCORES:
                own = groups[""]
            self.levels[key] = AdaptiveLevel(1 - coverage, own)
        return self.levels[key]


def predict(
    model: ProductModel, rows: ForecastRows, resolved: pl.DataFrame
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The model's forecasts of some rows, in the `forecasts` columns, and their attributions.

    `resolved` holds the model's earlier forecasts whose outcome is known, in order of when it
    was, each with its quantiles' range before calibration in units of volatility
    (`LIVE_FORECASTS_SCHEMA`), from which the ranges have adapted.
    """
    if rows.names != model.names:
        raise RuntimeError(f"model {model.version} reads other features: train a new one")
    volatility = rows.volatility
    units = np.where(volatility > 0, volatility, model.median_volatility)
    quantiles = rearrange(model.boosters.predict(rows.features))
    vix = rows.frame.get_column("vix").to_numpy()
    terciles = np.searchsorted(np.asarray(model.vix_breakpoints), vix) + 1
    frame = rows.frame.with_columns(pl.Series("vix_tercile", terciles, dtype=pl.Int8))
    keys = [group_key(row) for row in frame.select(GROUPS).iter_rows()]
    adapted = _Adapted(model, {})
    for row in resolved.iter_rows(named=True):
        group = group_key(tuple(row[name] for name in GROUPS))
        outcome = row["realized"] / row["unit"]
        for coverage in SHOWN:
            low, high = (row[f"raw_{end}_{round(coverage * 100)}"] for end in ("lower", "upper"))
            adapted.learn(coverage, group, max(low - outcome, outcome - high))
    columns: dict[str, np.ndarray] = {
        f"q{round(level * 100):02d}": quantiles[:, position] * units
        for position, level in enumerate(LEVELS)
    }
    columns["unit"] = units
    for coverage in SHOWN:
        low, high = (quantiles[:, LEVELS.index(level)] for level in RANGES[coverage])
        widening = np.array([adapted.widening(coverage, key) for key in keys])
        middle = (low + high) / 2
        percent = round(coverage * 100)
        columns[f"raw_lower_{percent}"], columns[f"raw_upper_{percent}"] = low, high
        columns[f"lower_{percent}"] = np.minimum(low - widening, middle) * units
        columns[f"upper_{percent}"] = np.maximum(high + widening, middle) * units
    explained = attributions(
        frame.select("event_id", "cik", "role"),
        rows.names,
        rows.groups,
        rows.features,
        units,
        model.boosters,
    )
    return frame.hstack(pl.DataFrame(columns)), explained


LIVE_FORECASTS_SCHEMA: dict[str, pl.DataType] = {
    **IMPACT_FORECASTS_SCHEMA,
    # What the online calibration learns from once the outcome is known: the range before
    # calibration, in units of the firm's volatility, and the unit.
    "unit": pl.Float64(),
    **{
        f"raw_{end}_{round(coverage * 100)}": pl.Float64()
        for coverage in SHOWN
        for end in ("lower", "upper")
    },
}


def model_partition(corpus: str, task: ForecastTask, trained_on: date) -> str:
    return f"{corpus}-{task.name}-{trained_on:%Y%m%d}"


def _model_parts(partition: str) -> tuple[str, ForecastTask, date]:
    corpus, moment, outcome, day = partition.split("-")
    return corpus, task_named(f"{moment}-{outcome}"), datetime.strptime(day, "%Y%m%d").date()


def _product_models(context: Context, partition: str) -> pl.DataFrame:
    corpus, task, trained_on = _model_parts(partition)
    require_opened()
    rows = load_rows(context, corpus, task, Sample.EVERYTHING)
    model = None if rows.frame.is_empty() else train(rows, trained_on)
    return pl.DataFrame(model.rows() if model else [], schema=PRODUCT_MODELS_SCHEMA)


PRODUCT_MODELS = Step(
    name="product_models",
    version="1",
    compute=_product_models,
    # The versions trained so far: `disprop forecast train` adds one by naming its partition.
    partitions=lambda context: context.tables.partitions("product_models"),
    inputs=ROW_INPUTS,
    reads=lambda _, partition: row_reads(*_model_parts(partition)[:2]),
    partition_parameters=lambda _: FEATURES.configuration(),
    # A trained version is a record: later data trains a new one instead of changing it.
    volatile=True,
    checks=(checks.schema(PRODUCT_MODELS_SCHEMA), checks.not_null("task", "part", "payload")),
)


def latest_model(context: Context, corpus: str, task: ForecastTask) -> ProductModel | None:
    """The newest trained version for a task."""
    prefix = f"{corpus}-{task.name}-"
    versions = [
        one for one in context.tables.partitions("product_models") if one.startswith(prefix)
    ]
    if not versions:
        return None
    frame = context.tables.read("product_models", [max(versions)])
    return None if frame.is_empty() else ProductModel.of(frame)


def _placeholders(context: Context, firms: pl.DataFrame, closed: pl.Series) -> pl.DataFrame:
    """The firms (`event_id`, `cik`, `role`) that would qualify by their latest close, at least $5
    in one of the last five sessions `closed`.

    An outcome that is not known is no reason to leave a row out of a live forecast, so they stand
    in the outcomes.
    """
    latest = (
        context.tables.read("universe", columns=("session", "cik", "close"))
        .sort("session")
        .group_by("cik")
        .agg(pl.col("close").last(), pl.col("session").last())
    )
    return (
        firms.join(latest, on="cik")
        .filter(pl.col("close") >= MIN_PRICE, pl.col("session") >= closed.sort().tail(5).min())
        .select("event_id", "cik", "role", pl.lit(True).alias("qualified"))
    )


def _measured_firms(events: pl.DataFrame, pairs: pl.DataFrame) -> pl.DataFrame:
    """Each Event's Source and Targets (`event_id`, `cik`, `role`)."""
    return pl.concat(
        [
            events.select("event_id", "cik", pl.lit(SOURCE_ROLE).alias("role")),
            pairs.filter(pl.col("role") != "control").select("event_id", "cik", "role").unique(),
        ]
    ).join(events.select("event_id"), on="event_id", how="semi")


def due_releases(context: Context, corpus: str, now: datetime) -> pl.DataFrame:
    """The releases expected today that are still to come, in the shape of the `events` table."""
    tables = context.tables
    feeds = tables.partitions("earnings_dates")
    if not feeds:
        return pl.DataFrame(schema=EVENTS_SCHEMA)
    earnings = pl.col("event_class") == "earnings"
    accepted = pl.col("first_accepted_at").alias("accepted_at")
    released = pl.concat(
        [
            tables.read("event_filings").filter(earnings).select("cik", "accepted_at"),
            tables.read("events", [corpus]).filter(earnings).select("cik", accepted),
        ]
    )
    universe = tables.read("universe", columns=("session", "cik", "in_universe"))
    latest = universe.filter(pl.col("session") == pl.col("session").max(), pl.col("in_universe"))
    return expected_releases(
        tables.read("earnings_dates", [max(feeds)]),
        released,
        latest.get_column("cik"),
        tables.read("sessions"),
        now,
    )


def pre_event_rows(
    context: Context, corpus: str, task: ForecastTask, now: datetime
) -> ForecastRows | None:
    """The task's rows for the releases expected today, as their Events' would be before them."""
    tables = context.tables
    events = due_releases(context, corpus, now)
    if events.is_empty():
        return None
    sessions = tables.read("sessions")
    links = open_periods(tables)
    pairs = (
        pl.DataFrame(schema=PAIRS_SCHEMA)
        if links is None
        else event_pairs(
            events,
            links[1],
            links[0],
            # An Event whose Day 0 is to come has no control firms, which no forecast reads.
            tables.read(
                "universe", columns=("session", "cik", "in_universe", "sic", "market_cap", "close")
            ).clear(),
            every_event(context, corpus),
            pl.DataFrame(schema={"cik": pl.Int64(), "reacting": pl.Date()}),
            pl.DataFrame(schema={"cik": pl.Int64(), "created_at": pl.Datetime("us", "UTC")}),
            sessions.select("session", "close_at"),
        )
    )
    company = (
        pl.scan_parquet(tables.glob("company_features"))
        .filter(pl.col("cik").is_in(events.get_column("cik").implode()))
        .collect()
    )
    state = event_features(
        events,
        events.rename({"event_id": "accession"}),
        company,
        tables.read("regime_features"),
        sessions,
    )
    moments = state.select("event_id", "cutoff")
    closed = sessions.filter(pl.col("close_at") + SETTLED <= now).get_column("session")
    firms = _measured_firms(events, pairs)
    content = [content_partition(corpus, content_moment(task.moment))]
    return forecast_rows(
        task,
        _placeholders(context, firms, closed).with_columns(pl.lit(0.0).alias("announcement_car")),
        events,
        state,
        events.select(
            "event_id",
            pl.col("first_accepted_at").alias("known_at"),
            pl.lit("scheduled_release").alias("release_kind"),
        ),
        features_of_pairs(
            context,
            corpus,
            pairs,
            events.select("event_id", "day0", pl.col("first_accepted_at").alias("moment")).join(
                moments, on="event_id"
            ),
            tables.read("shock_cards", [corpus], MENTION_COLUMNS).clear(),
        ),
        _past_of(context, corpus, firms, events, moments),
        sessions,
        tables.read("event_tone", content).clear(),
    )


def _past_of(
    context: Context,
    corpus: str,
    firms: pl.DataFrame,
    events: pl.DataFrame,
    moments: pl.DataFrame,
) -> pl.DataFrame:
    """The past outcomes of some Events that have not happened, with those that have."""
    outcomes, history, own, industries = past_inputs(context, corpus)
    waiting = firms.select(
        "event_id",
        "cik",
        "role",
        pl.lit(None, pl.Float64).alias("announcement_car"),
        pl.lit(True).alias("qualified"),
    )
    named = events.select(
        "event_id",
        pl.col("cik").alias("source_cik"),
        pl.lit(None, pl.Datetime("us", "UTC")).alias("closed_at"),
    ).join(moments, on="event_id")
    codes = (
        context.tables.read("universe", columns=("session", "cik", "sic"))
        .sort("session")
        .unique("cik", keep="last")
        .select("cik", pl.col("sic").str.slice(0, 3).alias("sic3"))
    )
    return past_outcomes(
        pl.concat([outcomes.select(waiting.columns), waiting]),
        pl.concat([history, named.select(history.columns)]),
        own,
        pl.concat([industries, firms.select("event_id", "cik").unique().join(codes, on="cik")]),
    ).join(events, on="event_id", how="semi")


def live_rows(
    context: Context, corpus: str, task: ForecastTask, now: datetime
) -> ForecastRows | None:
    """The task's rows for the live Events whose forecast is due by `now` and not yet resolved."""
    if task.moment is Moment.PRE_EVENT:
        return pre_event_rows(context, corpus, task, now)
    tables = context.tables
    sessions = tables.read("sessions")
    closed = sessions.filter(pl.col("close_at") + SETTLED <= now).get_column("session")
    events = tables.read("events", [corpus])
    if task.moment is Moment.POST_REACTION:
        events = events.filter(pl.col("window_end").is_in(closed.implode()))
    else:
        events = events.filter(~pl.col("day0").is_in(closed.implode()))
    if events.is_empty():
        return None
    firms = _measured_firms(events, tables.read("event_pairs", [corpus]))
    measured = _placeholders(context, firms, closed).join(
        tables.read("outcomes", [corpus]).select("event_id", "cik", "role", "announcement_car"),
        on=["event_id", "cik", "role"],
        how="left",
    )
    if task.moment is Moment.POST_REACTION:
        measured = measured.filter(pl.col("announcement_car").is_not_null())
    else:
        measured = measured.with_columns(pl.lit(0.0).alias("announcement_car"))
    if task.column != "announcement_car":
        measured = measured.with_columns(pl.lit(0.0).alias(task.column))
    partition = [content_partition(corpus, content_moment(task.moment))]
    return forecast_rows(
        task,
        measured,
        events,
        tables.read("event_features", [corpus]),
        tables.read("event_content", partition),
        tables.read("pair_features", [corpus]),
        tables.read("past_outcomes", [corpus]),
        sessions,
        tables.read("event_tone", partition),
    )


def resolved_forecasts(
    logged: pl.DataFrame, outcomes: pl.DataFrame, task: ForecastTask, version: str, now: datetime
) -> pl.DataFrame:
    """A model version's logged forecasts of a task whose outcome is known by `now`, with it, in
    the order the outcomes resolved."""
    return (
        logged.filter(
            pl.col("moment") == str(task.moment),
            pl.col("outcome") == task.outcome,
            pl.col("model") == version,
            pl.col("resolved_at") <= now,
        )
        .drop("realized")
        .join(
            outcomes.select(
                "event_id", "cik", "role", pl.col(task.column).alias("realized")
            ).filter(pl.col("realized").is_not_null()),
            on=["event_id", "cik", "role"],
        )
        .sort("resolved_at", "known_at", "event_id", "cik", "role")
    )


def live_forecasts(
    context: Context,
    corpus: str,
    task: ForecastTask,
    logged: pl.DataFrame,
    now: datetime | None = None,
) -> pl.DataFrame:
    """The forecasts due now that the log does not hold yet, by the newest model, each known when
    it is made."""
    require_opened()
    moment = now or datetime.now(UTC)
    model = latest_model(context, corpus_of_models(context, task), task)
    rows = live_rows(context, corpus, task, moment) if model is not None else None
    if model is None or rows is None or rows.frame.is_empty():
        return pl.DataFrame(schema=LIVE_FORECASTS_SCHEMA)
    done = logged.filter(
        pl.col("moment") == str(task.moment), pl.col("outcome") == task.outcome
    ).select("event_id", "cik", "role")
    wanted = (
        rows.frame.with_row_index("_row")
        .join(done, on=["event_id", "cik", "role"], how="anti")
        .get_column("_row")
        .to_numpy()
    )
    if not len(wanted):
        return pl.DataFrame(schema=LIVE_FORECASTS_SCHEMA)
    new = ForecastRows(task, rows.frame[wanted], rows.names, rows.groups, rows.features[wanted], {})
    events = context.tables.read("events", [corpus])
    past = resolved_forecasts(
        as_happened(logged, events),
        context.tables.read("outcomes", [corpus]),
        task,
        model.version,
        moment,
    )
    made, explained = predict(model, new, past)
    if task.moment is Moment.PRE_EVENT:
        events = due_releases(context, corpus, moment)
    shaped = served(
        task,
        made.with_columns(pl.lit(None, pl.Float64).alias("outcome")),
        explained,
        events,
        context.tables.read("sessions"),
        model.version,
    ).with_columns(pl.lit(moment).cast(pl.Datetime("us", "UTC")).alias("known_at"))
    raw = [name for name in LIVE_FORECASTS_SCHEMA if name not in IMPACT_FORECASTS_SCHEMA]
    return (
        shaped.join(made.select("event_id", "cik", "role", *raw), on=["event_id", "cik", "role"])
        # A forecast made after its outcome is no forecast.
        .filter(pl.col("resolved_at") > moment)
        .select(LIVE_FORECASTS_SCHEMA.keys())
    )


def corpus_of_models(context: Context, task: ForecastTask) -> str:
    """The corpus whose models serve the live Events: the full one where it was trained."""
    trained = {
        one.split("-")[0]
        for one in context.tables.partitions("product_models")
        if f"-{task.name}-" in one
    }
    return "full" if "full" in trained or not trained else sorted(trained)[0]


STEPS = (IMPACT_FORECASTS, PRODUCT_MODELS)
