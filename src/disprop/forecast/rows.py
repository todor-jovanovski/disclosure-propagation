"""The rows a forecast task is trained and scored on: its features as one matrix, and its outcome.

One row is one forecast: a Source's own reaction to its Event, or one Target's Transfer or Drift.
The features are the groups of spec 11.2 that the Prediction moment knows (spec 4.4): before the
Event, the firms' state and past, the Link and the calendar; at the Release moment also the
disclosure's attributes, its content and whether it names the Target; at Post-reaction also the
Announcement window's reactions. Every forecaster reads the same matrix: numbers as they are,
categories as one indicator per value, ordered levels as their rank, and a missing value as NaN.

The sample follows the Pre-registration. A forecast needs its outcome and a qualified firm, a
Target with an Event of its own in the window is left out of Transfer, Pre-event forecasts exist for
scheduled releases and Release forecasts for Events with Filing lag zero. Events of the Final
holdout are left out until it is opened, and those after it are only for the product's models.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum, auto

import numpy as np
import polars as pl

from disprop.forecast.content import (
    CONTENT_COLUMNS,
    EVENT_CONTENT_SCHEMA,
    TONES,
    content_partition,
)
from disprop.forecast.tasks import SOURCE_ROLE, TARGET_ROLES, ForecastTask, Moment
from disprop.network import LEVELS
from disprop.pipeline import Context, Read
from disprop.preregistration import (
    FINAL_HOLDOUT_END,
    FINAL_HOLDOUT_START,
    require_frozen,
    require_opened,
)
from disprop.sectors import SECTORS
from disprop.sessions import with_ordinals
from disprop.steps.events import MATERIAL_ITEMS
from disprop.steps.novelty import KIND_STRENGTH

# What `load_rows` reads, which a step that calls it declares.
ROW_INPUTS = (
    "outcomes",
    "events",
    "event_features",
    "event_content",
    "event_tone",
    "pair_features",
    "past_outcomes",
    "sessions",
)
# Rows copied at once, so that a matrix of millions of rows is filled without a second one.
CHUNK = 65_536

FLOWS = ("goods", "services", "ip_license", "distribution")
TIMES_OF_DAY = ("before_open", "during_session", "after_close", "closed_day")
_COMPANY_NUMBERS = (
    "log_market_cap",
    "size_group",
    "beta",
    "total_vol_60",
    "idiosyncratic_vol_60",
    "typical_move",
    "amihud_60",
    "log_dollar_volume_60",
)


@dataclass(frozen=True)
class Feature:
    name: str
    # The group of spec 11.2 it belongs to.
    group: str
    value: pl.Expr


@dataclass(frozen=True)
class ForecastRows:
    """A task's forecasts in order of the session they are made for."""

    task: ForecastTask
    # event_id, cik, role, day0, session, ordinal, resolved, event_class, size_group, vix, outcome.
    frame: pl.DataFrame
    names: list[str]
    groups: list[str]
    features: np.ndarray = field(repr=False)
    # Columns only some forecasters read in place of features: FinBERT's tone of the disclosures
    # and the Transfer to the Target's industry (`readings`).
    extras: dict[str, np.ndarray] = field(default_factory=dict, repr=False)

    def column(self, name: str) -> np.ndarray:
        return self.features[:, self.names.index(name)].astype(np.float64)

    def extra(self, name: str) -> np.ndarray:
        return self.extras[name].astype(np.float64)

    @property
    def outcomes(self) -> np.ndarray:
        return self.frame.get_column("outcome").to_numpy()

    @property
    def volatility(self) -> np.ndarray:
        """The volatility of the firm whose outcome is forecast, as its typical move before the
        Event; NaN where it is unknown."""
        return self.column(f"{self.task.firm}_typical_move")


def _numbers(group: str, names: Sequence[str]) -> list[Feature]:
    return [Feature(name, group, pl.col(name)) for name in names]


def _indicators(group: str, column: str, values: Sequence[str]) -> list[Feature]:
    """One column per value of a category; a missing or other value is in none of them."""
    return [
        Feature(f"{column}_{value}", group, (pl.col(column) == value).fill_null(False))
        for value in values
    ]


def _level(column: str) -> Feature:
    """An ordered Link attribute as its rank among the stated levels, weakest first."""
    stated = [level for level in LEVELS[column] if level != "not_applicable"]
    rank = pl.col(column).replace_strict(
        stated, list(range(len(stated))), default=None, return_dtype=pl.Float32
    )
    return Feature(column, "link", rank)


def _company(firm: str) -> list[Feature]:
    return [
        *_numbers(firm, [f"{firm}_{name}" for name in _COMPANY_NUMBERS]),
        *_indicators(firm, f"{firm}_sector", SECTORS),
        *_numbers(firm, [f"{firm}_past_reaction", f"{firm}_past_reactions"]),
    ]


def event_features(task: ForecastTask) -> list[Feature]:
    """The features an Event's forecasts share: calendar, regime, Source, content."""
    features = [
        *_numbers(
            "regime",
            ["vix", "market_vol_20", "weekly_events", "weekday", "month", "pre_holiday"],
        ),
        *_company("source"),
    ]
    if task.moment is Moment.PRE_EVENT:
        return features
    features += [
        Feature("event_earnings", "source", pl.col("event_class") == "earnings"),
        *(
            Feature(f"event_{kind}", "source", pl.col("material_kinds").list.contains(kind))
            for kind in MATERIAL_ITEMS.values()
        ),
        *_numbers("source", ["filing_lag"]),
        *_indicators("source", "time_of_day", TIMES_OF_DAY),
        *_indicators("source", "release_kind", tuple(KIND_STRENGTH)),
        *_numbers("content", CONTENT_COLUMNS),
    ]
    if task.moment is Moment.POST_REACTION:
        features += _numbers("prices", ["source_reaction"])
    return features


def target_features(task: ForecastTask) -> list[Feature]:
    """The features of one Target and its Link to the Source."""
    features = [
        *_company("target"),
        *_numbers(
            "target",
            [
                "target_past_transfer",
                "target_past_transfer_size",
                "target_past_transfers",
                "target_links",
                "target_unnamed_share",
            ],
        ),
        *_indicators("link", "role", TARGET_ROLES),
        *_indicators("link", "flow", FLOWS),
        *(_level(attribute) for attribute in LEVELS),
        *_numbers(
            "link",
            [
                "revenue_share",
                "disclosed_by_source",
                "disclosed_by_target",
                "link_reports",
                "link_age_days",
                "same_sic3",
                "return_correlation",
                "correlation_partner",
                "product_peer",
                "product_similarity",
            ],
        ),
    ]
    if task.moment is Moment.RELEASE:
        features += _numbers("link", ["mentions_at_release"])
    if task.moment is Moment.POST_REACTION:
        features += [
            *_numbers("link", ["mentions"]),
            *_numbers("prices", ["target_reaction"]),
            *_numbers("target", ["own_event"]),
        ]
    return features


def _values(frame: pl.DataFrame, features: Sequence[Feature]) -> np.ndarray:
    return (
        frame.select(feature.value.cast(pl.Float32).alias(feature.name) for feature in features)
        .to_numpy()
        .astype(np.float32)
    )


def _event_frame(
    task: ForecastTask,
    events: pl.DataFrame,
    state: pl.DataFrame,
    content: pl.DataFrame,
    past: pl.DataFrame,
    reactions: pl.DataFrame,
    sessions: pl.DataFrame,
) -> pl.DataFrame:
    """The Events forecast at the task's moment, each with what its forecasts share."""
    renamed = {name: f"source_{name}" for name in (*_COMPANY_NUMBERS, "sector")}
    own_past = past.filter(pl.col("role") == SOURCE_ROLE).select(
        "event_id",
        pl.col("past_reaction").alias("source_past_reaction"),
        pl.col("past_reactions").alias("source_past_reactions"),
    )
    frame = (
        events.select("event_id", "day0", "window_end", pl.col("filing_lag").alias("_lag"))
        .join(state.drop("known_at", "cik").rename(renamed), on="event_id")
        .join(content.drop("known_at"), on="event_id")
        .join(own_past, on="event_id", how="left")
        .join(reactions, on="event_id", how="left")
    )
    if task.moment is Moment.PRE_EVENT:
        frame = frame.filter(pl.col("release_kind") == "scheduled_release")
    if task.moment is Moment.RELEASE:
        frame = frame.filter(pl.col("_lag") == 0)
    made_for = "window_end" if task.moment is Moment.POST_REACTION else "day0"
    beyond = task.horizon if task.moment is Moment.POST_REACTION else 0
    dated = with_ordinals(with_ordinals(frame, sessions, "day0"), sessions, "window_end")
    return dated.with_columns(
        pl.col(made_for).alias("session"),
        pl.col(f"{made_for}_ordinal").alias("ordinal"),
        (pl.col("window_end_ordinal") + beyond).alias("resolved"),
    ).sort("ordinal", "event_id")


def forecast_rows(
    task: ForecastTask,
    outcomes: pl.DataFrame,
    events: pl.DataFrame,
    state: pl.DataFrame,
    content: pl.DataFrame,
    pairs: pl.DataFrame,
    past: pl.DataFrame,
    sessions: pl.DataFrame,
    tones: pl.DataFrame,
) -> ForecastRows:
    """The task's rows from the tables of one corpus: `outcomes`, `events`, the Events' features
    (`state`), `content` at the task's moment, `pairs` (`pair_features`), `past` outcomes and the
    trading calendar; and `tones`, the Events' FinBERT tone at the task's moment."""
    reactions = outcomes.filter(pl.col("role") == SOURCE_ROLE).select(
        "event_id", pl.col("announcement_car").alias("source_reaction")
    )
    shared = _event_frame(task, events, state, content, past, reactions, sessions)
    measured = outcomes.filter(
        pl.col("role").is_in(task.roles),
        pl.col("qualified"),
        pl.col(task.column).is_not_null(),
    ).select(
        "event_id",
        "cik",
        "role",
        pl.col(task.column).alias("outcome"),
        pl.col("announcement_car").alias("target_reaction"),
    )
    if task.firm == "target":
        firm = past.select(
            "event_id",
            "cik",
            "role",
            *(
                pl.col(name).alias(f"target_{name}")
                for name in past.columns
                if name.startswith("past_")
            ),
            "industry_transfer",
        )
        keys = ["event_id", "cik", "role"]
        measured = measured.join(pairs, on=keys).join(firm, on=keys, how="left")
        if task.outcome == "transfer":
            measured = measured.filter(~pl.col("own_event"))
    rows = (
        measured.join(
            shared.with_row_index("_event").select(
                "_event",
                "event_id",
                "day0",
                "session",
                "ordinal",
                "resolved",
                "cutoff",
                "event_class",
                "vix",
                "source_size_group",
            ),
            on="event_id",
        )
        .with_columns(pl.col(f"{task.firm}_size_group").fill_null(0).alias("size_group"))
        .sort("ordinal", "event_id", "cik", "role")
    )
    if task.firm == "target" and task.moment is Moment.PRE_EVENT:
        # A Link evidenced only once the market could react is no news from before the Event.
        rows = rows.filter(pl.col("known_at") < pl.col("cutoff"))
    common = event_features(task)
    own = target_features(task) if task.firm == "target" else []
    features = np.empty((rows.height, len(common) + len(own)), dtype=np.float32)
    event_values = _values(shared, common)
    event_of = rows.get_column("_event").to_numpy()
    for start in range(0, rows.height, CHUNK):
        chunk = slice(start, start + CHUNK)
        features[chunk, : len(common)] = event_values[event_of[chunk]]
        if own:
            features[chunk, len(common) :] = _values(rows[chunk], own)
    columns = [*common, *own]
    return ForecastRows(
        task,
        rows.select(
            "event_id",
            "cik",
            "role",
            "day0",
            "session",
            "ordinal",
            "resolved",
            "event_class",
            "size_group",
            "vix",
            "outcome",
        ),
        [feature.name for feature in columns],
        [feature.group for feature in columns],
        features,
        _extras(rows, tones if task.moment is not Moment.PRE_EVENT else tones.clear()),
    )


def _extras(rows: pl.DataFrame, tones: pl.DataFrame) -> dict[str, np.ndarray]:
    """The columns beside the features, in order of the rows."""
    toned = rows.select("event_id").join(tones, on="event_id", how="left", maintain_order="left")
    found = toned.select(pl.col(name).cast(pl.Float32).alias(f"sentiment_{name}") for name in TONES)
    if "industry_transfer" in rows.columns:
        found = found.with_columns(rows.get_column("industry_transfer").cast(pl.Float32))
    return {name: found.get_column(name).to_numpy() for name in found.columns}


class Sample(StrEnum):
    """Whose Events a task's rows hold."""

    # Those before the Final holdout.
    WALK_FORWARD = auto()
    # Those and the Final holdout's own, once it is opened.
    HOLDOUT = auto()
    # Every Event, those after the holdout too, once it is opened: what the product learns from.
    EVERYTHING = auto()


def sampled_events(events: pl.DataFrame, sample: Sample) -> pl.DataFrame:
    """The sample's Events. The Final holdout's leaves out the few whose Announcement window
    straddles its start: their Drift belongs to the walk-forward years, although it starts in the
    holdout."""
    day0 = pl.col("day0")
    if sample is Sample.WALK_FORWARD:
        return events.filter(day0 < FINAL_HOLDOUT_START)
    if sample is Sample.HOLDOUT:
        return events.filter(
            day0.is_between(FINAL_HOLDOUT_START, FINAL_HOLDOUT_END)
            | (pl.col("window_end") < FINAL_HOLDOUT_START)
        )
    return events


def content_moment(moment: Moment) -> Moment:
    """The moment whose content a task reads; before the Event, only its Release kind."""
    return Moment.POST_REACTION if moment is Moment.POST_REACTION else Moment.RELEASE


def row_reads(corpus: str, task: ForecastTask) -> dict[str, Read]:
    corpus_wide = ("outcomes", "events", "event_features", "pair_features", "past_outcomes")
    return {
        **{dataset: [corpus] for dataset in corpus_wide},
        **{
            dataset: [content_partition(corpus, content_moment(task.moment))]
            for dataset in ("event_content", "event_tone")
        },
    }


def load_rows(context: Context, corpus: str, task: ForecastTask, sample: Sample) -> ForecastRows:
    """A corpus's rows for a task, with the Final holdout's Events only where it is opened.

    The latest task's rows are kept for the partitions that read them next.
    """
    require_frozen()
    if sample is not Sample.WALK_FORWARD:
        require_opened()

    def build() -> ForecastRows:
        tables = context.tables
        moment = content_moment(task.moment)
        columns = (
            ["event_id", "known_at", "release_kind"]
            if task.moment is Moment.PRE_EVENT
            else list(EVENT_CONTENT_SCHEMA)
        )
        return forecast_rows(
            task,
            tables.read("outcomes", [corpus]),
            sampled_events(tables.read("events", [corpus]), sample),
            tables.read("event_features", [corpus]),
            tables.read("event_content", [content_partition(corpus, moment)], columns),
            tables.read("pair_features", [corpus]),
            tables.read("past_outcomes", [corpus]),
            tables.read("sessions"),
            tables.read("event_tone", [content_partition(corpus, moment)]),
        )

    return context.shared(
        f"forecast rows/{corpus}/{task.name}/{sample}", ROW_INPUTS, build, slot="forecast rows"
    )
