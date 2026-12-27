"""An Event's content as features (spec 6.5, 11.2): its Shock card's components, its surprise
measures and its guidance changes, as its disclosures known at a Prediction moment state them.

The Predictive track learns for itself how much a statement's magnitude and Novelty weigh, so it
reads the components of the net signed intensity that the Explanatory track weighs: for every
Channel, Scope and timing, the statements that say up less those that say down, apart by magnitude
and by whether they are novel (new or changed) or reiterated. A Channel without a quantity
direction (spec 6.3) has one cell of its own, Corporate control one for each subtype, and its
statements all count as one; a change of control without a stated subtype counts only by its Tone
and in the total. Beside the components stand each cell's number of statements, each Channel's
favorable statements less its unfavorable ones, and the number of statements in all.

A partition holds one corpus at one Prediction moment that knows content. At the Release moment an
Event holds the disclosures accepted by its first acceptance, at Post-reaction all of them, since
each is accepted before its Announcement window closes (spec 4.2, 4.4). An Event has a row only once
the Shock statements of all those disclosures have been read, so an Event outside a run's scope is
missing rather than empty.

`event_tone` holds the content representation the taxonomy is compared with: FinBERT's tone of the
same disclosures.
"""

from collections.abc import Sequence
from typing import get_args

import numpy as np
import polars as pl

from disprop import checks
from disprop.figures import GuidedItem
from disprop.forecast.tasks import Moment
from disprop.pipeline import Context, Read, Step
from disprop.statements import Channel, ControlSubtype, Magnitude, Scope, Timing
from disprop.steps.novelty import event_kinds
from disprop.steps.surprises import GUIDANCE_CHANGES_SCHEMA, SURPRISE_MEASURES_SCHEMA
from disprop.steps.tone import FINBERT_TONE_SCHEMA
from disprop.surprises import MEASURES

CONTENT_MOMENTS = (Moment.RELEASE, Moment.POST_REACTION)

CHANNELS: tuple[str, ...] = get_args(Channel)
# Channels whose statements have no quantity direction (spec 6.3).
UNDIRECTED = ("corporate_control", "reporting_integrity", "idiosyncratic")
MAGNITUDES: tuple[str, ...] = get_args(Magnitude)
# New and changed statements weigh the same in the Explanatory track, reiterated ones less.
STANDINGS = ("novel", "reiterated")
DIRECTED_CELLS = tuple(
    f"{channel}_{scope}_{timing}"
    for channel in CHANNELS
    if channel not in UNDIRECTED
    for scope in get_args(Scope)
    for timing in get_args(Timing)
)
UNDIRECTED_CELLS = (
    *(
        f"corporate_control_{subtype}"
        for subtype in get_args(ControlSubtype)
        if subtype != "not_applicable"
    ),
    "reporting_integrity",
    "idiosyncratic",
)
CELLS = (*DIRECTED_CELLS, *UNDIRECTED_CELLS)

NET_COLUMNS = tuple(
    f"net_{cell}_{magnitude}_{standing}"
    for cell in CELLS
    for magnitude in MAGNITUDES
    for standing in STANDINGS
)
COUNT_COLUMNS = tuple(f"count_{cell}" for cell in CELLS)
TONE_COLUMNS = tuple(f"tone_{channel}" for channel in CHANNELS)
STATEMENT_COLUMNS = (*NET_COLUMNS, *COUNT_COLUMNS, *TONE_COLUMNS, "statements")
GUIDANCE_COLUMNS = tuple(f"guidance_change_{item}" for item in get_args(GuidedItem))
SURPRISE_COLUMNS = tuple(MEASURES.values())
CONTENT_COLUMNS = (
    *STATEMENT_COLUMNS,
    *SURPRISE_COLUMNS,
    *GUIDANCE_COLUMNS,
    "guidance_initiated",
    "guidance_withdrawn",
)

# What a statement's features come from; a corpus's quotes are too large to read along.
CARD_COLUMNS = (
    "event_id",
    "accession",
    "channel",
    "quantity_direction",
    "tone",
    "scope",
    "timing",
    "magnitude",
    "novelty",
    "control_subtype",
)

EVENT_CONTENT_SCHEMA: dict[str, pl.DataType] = {
    "event_id": pl.String(),
    # The latest acceptance among the disclosures the moment knows.
    "known_at": pl.Datetime("us", "UTC"),
    # The strongest verified Release kind among them; null when none is known.
    "release_kind": pl.String(),
    **{name: pl.Int16() for name in STATEMENT_COLUMNS},
    # The first known disclosure's measure where it could be computed.
    **{name: pl.Float64() for name in SURPRISE_COLUMNS},
    # The mean change of an item's guidance over the horizons it is given for.
    **{name: pl.Float64() for name in GUIDANCE_COLUMNS},
    # Guidance items given without earlier guidance to compare with, and withdrawn ones.
    "guidance_initiated": pl.Int16(),
    "guidance_withdrawn": pl.Int16(),
}

# An Event's FinBERT tone, by the `finbert_tone` column each measure averages.
TONES = {
    "net_tone": "net_tone",
    "positive": "positive_probability",
    "negative": "negative_probability",
}
EVENT_TONE_SCHEMA: dict[str, pl.DataType] = {
    "event_id": pl.String(),
    "known_at": pl.Datetime("us", "UTC"),
    **{name: pl.Float64() for name in TONES},
}


def known_disclosures(
    events: pl.DataFrame, disclosures: pl.DataFrame, moment: Moment
) -> pl.DataFrame:
    """Each Event's disclosures known at a moment (`event_id`, `accession`, `accepted_at`).

    `events` holds `event_id`, `first_accepted_at` and `accessions`; `disclosures` when each was
    accepted (`accession`, `accepted_at`).
    """
    members = (
        events.select("event_id", "first_accepted_at", pl.col("accessions").alias("accession"))
        .explode("accession")
        .join(disclosures.select("accession", "accepted_at"), on="accession")
    )
    if moment is Moment.RELEASE:
        members = members.filter(pl.col("accepted_at") <= pl.col("first_accepted_at"))
    return members.select("event_id", "accession", "accepted_at")


def _cell() -> pl.Expr:
    """The cell a statement belongs to; null for a change of control without a subtype."""
    channel = pl.col("channel")
    return (
        pl.when(channel == "corporate_control")
        .then(pl.format("corporate_control_{}", pl.col("control_subtype")))
        .when(channel.is_in(UNDIRECTED))
        .then(channel)
        .otherwise(pl.format("{}_{}_{}", channel, pl.col("scope"), pl.col("timing")))
    )


def _index(expression: pl.Expr, names: Sequence[str]) -> pl.Expr:
    return expression.replace_strict(
        list(names), list(range(len(names))), default=None, return_dtype=pl.Int64
    )


def _summed(rows: pl.DataFrame, column: str, value: str, events: int, width: int) -> np.ndarray:
    """Each Event's sum of `value` by the index in `column`, one column per index."""
    kept = rows.filter(pl.col(column).is_not_null())
    total = np.zeros((events, width), dtype=np.int16)
    np.add.at(
        total,
        (kept.get_column("_event").to_numpy(), kept.get_column(column).to_numpy()),
        kept.get_column(value).to_numpy().astype(np.int16),
    )
    return total


def statement_features(event_ids: pl.Series, statements: pl.DataFrame) -> pl.DataFrame:
    """The Shock card columns of each Event in `event_ids`, in their order.

    `statements` holds the typed statements known at the moment (`event_id`, `channel`, `scope`,
    `timing`, `magnitude`, `novelty`, `quantity_direction`, `tone`, `control_subtype`).
    """
    events = pl.DataFrame({"event_id": event_ids}).with_row_index("_event")
    directed = ~pl.col("channel").is_in(UNDIRECTED)
    rows = (
        statements.join(events, on="event_id")
        .with_columns(_index(_cell(), CELLS).alias("_cell"))
        .with_columns(
            (
                pl.col("_cell") * len(MAGNITUDES) * len(STANDINGS)
                + _index(pl.col("magnitude"), MAGNITUDES) * len(STANDINGS)
                + (pl.col("novelty") == "reiterated").fill_null(False).cast(pl.Int64)
            ).alias("_component"),
            pl.when(directed)
            .then(
                pl.col("quantity_direction").replace_strict(
                    {"up": 1, "down": -1}, default=0, return_dtype=pl.Int64
                )
            )
            .otherwise(1)
            .alias("_sign"),
            _index(pl.col("channel"), CHANNELS).alias("_channel"),
            pl.col("tone")
            .replace_strict({"positive": 1, "negative": -1}, default=0, return_dtype=pl.Int64)
            .alias("_tone"),
            pl.lit(1).alias("_one"),
            pl.lit(0).alias("_all"),
        )
    )
    blocks = [
        (NET_COLUMNS, _summed(rows, "_component", "_sign", events.height, len(NET_COLUMNS))),
        (COUNT_COLUMNS, _summed(rows, "_cell", "_one", events.height, len(COUNT_COLUMNS))),
        (TONE_COLUMNS, _summed(rows, "_channel", "_tone", events.height, len(TONE_COLUMNS))),
        (("statements",), _summed(rows, "_all", "_one", events.height, 1)),
    ]
    return pl.DataFrame(
        {
            name: values[:, position]
            for names, values in blocks
            for position, name in enumerate(names)
        }
    )


def _surprises(known: pl.DataFrame, measures: pl.DataFrame) -> pl.DataFrame:
    """Each Event's SUE and revenue surprise from its first known disclosure that has one."""
    computed = known.join(
        measures.filter(pl.col("surprise").is_not_null()).select(
            "accession", "measure", "surprise"
        ),
        on="accession",
    ).sort("accepted_at", "accession")
    return computed.group_by("event_id").agg(
        pl.col("surprise").filter(pl.col("measure") == measure).first().alias(measure)
        for measure in SURPRISE_COLUMNS
    )


def _guidance(known: pl.DataFrame, changes: pl.DataFrame) -> pl.DataFrame:
    """Each Event's mean guidance change per item and its initiated and withdrawn items."""
    stated = known.join(changes.select("accession", "item", "match", "change"), on="accession")
    return stated.group_by("event_id").agg(
        *(
            pl.col("change")
            .filter(pl.col("item") == name.removeprefix("guidance_change_"))
            .mean()
            .alias(name)
            for name in GUIDANCE_COLUMNS
        ),
        (pl.col("match") == "initiated").sum().alias("guidance_initiated"),
        (pl.col("match") == "withdrawn").sum().alias("guidance_withdrawn"),
    )


def event_content(
    known: pl.DataFrame,
    read: Sequence[str],
    cards: pl.DataFrame,
    release_kinds: pl.DataFrame,
    measures: pl.DataFrame,
    changes: pl.DataFrame,
) -> pl.DataFrame:
    """The content of each Event whose known disclosures have all been read.

    `known` holds the Events' disclosures known at the moment (`known_disclosures`), `read` the
    accessions whose Shock statements exist, `cards` the Shock cards, and the rest the Release
    kinds, surprise measures and guidance changes per disclosure.
    """
    events = (
        known.group_by("event_id")
        .agg(
            pl.col("accession")
            .is_in(pl.Series(read, dtype=pl.String).implode())
            .all()
            .alias("_read"),
            pl.col("accepted_at").max().alias("known_at"),
            pl.col("accession").alias("accessions"),
        )
        .filter("_read")
        .sort("event_id")
    )
    statements = cards.join(known.select("event_id", "accession"), on=["event_id", "accession"])
    kinds = event_kinds(events, release_kinds)
    return (
        events.select(
            "event_id",
            "known_at",
            pl.col("event_id")
            .replace_strict(kinds, default=None, return_dtype=pl.String)
            .alias("release_kind"),
        )
        .hstack(statement_features(events.get_column("event_id"), statements))
        .join(_surprises(known, measures), on="event_id", how="left")
        .join(_guidance(known, changes), on="event_id", how="left")
        .with_columns(pl.col("guidance_initiated", "guidance_withdrawn").fill_null(0))
        .select(EVENT_CONTENT_SCHEMA.keys())
        .cast(pl.Schema(EVENT_CONTENT_SCHEMA))
        .sort("event_id")
    )


def content_partition(corpus: str, moment: Moment) -> str:
    return f"{corpus}-{moment}"


def _parts(partition: str) -> tuple[str, Moment]:
    corpus, moment = partition.split("-")
    return corpus, Moment(moment)


def _reads(_: Context, partition: str) -> dict[str, Read]:
    corpus, _moment = _parts(partition)
    return {"events": [corpus], "disclosures": [corpus], "shock_cards": [corpus]}


def _of(
    context: Context, dataset: str, accessions: set[str], schema: dict[str, pl.DataType]
) -> pl.DataFrame:
    """The partitions of a per-disclosure dataset that exist among some disclosures."""
    present = sorted(accessions.intersection(context.tables.partitions(dataset)))
    if not present:
        return pl.DataFrame(schema=schema)
    return context.tables.read(dataset, present, list(schema))


def _event_content(context: Context, partition: str) -> pl.DataFrame:
    corpus, moment = _parts(partition)
    tables = context.tables
    known = known_disclosures(
        tables.read("events", [corpus]), tables.read("disclosures", [corpus]), moment
    )
    accessions = set(known.get_column("accession").to_list())
    return event_content(
        known,
        tables.partitions("shock_statements"),
        tables.read("shock_cards", [corpus], CARD_COLUMNS),
        _of(
            context,
            "release_kinds",
            accessions,
            {"accession": pl.String(), "release_kind": pl.String(), "kind_verified": pl.Boolean()},
        ),
        _of(context, "surprise_measures", accessions, SURPRISE_MEASURES_SCHEMA),
        _of(context, "guidance_changes", accessions, GUIDANCE_CHANGES_SCHEMA),
    )


EVENT_CONTENT = Step(
    name="event_content",
    version="1",
    compute=_event_content,
    partitions=lambda context: [
        content_partition(context.settings.corpus, moment) for moment in CONTENT_MOMENTS
    ],
    inputs=(
        "events",
        "disclosures",
        "shock_statements",
        "shock_cards",
        "release_kinds",
        "surprise_measures",
        "guidance_changes",
    ),
    reads=_reads,
    checks=(
        checks.schema(EVENT_CONTENT_SCHEMA),
        checks.not_null("event_id", "known_at", "statements"),
        checks.unique("event_id"),
        checks.in_range("statements", 0),
    ),
)


def event_tone(known: pl.DataFrame, tones: pl.DataFrame) -> pl.DataFrame:
    """Each Event's FinBERT tone from its disclosures known at the moment, each weighed by its
    sentences; an Event with a disclosure FinBERT has not read has none.

    `known` holds the Events' disclosures (`known_disclosures`), `tones` the `finbert_tone` rows.
    """
    weight = pl.col("sentences").cast(pl.Float64)
    return (
        known.join(tones.select("accession", "sentences", *TONES.values()), "accession", "left")
        .group_by("event_id")
        .agg(
            pl.col("accepted_at").max().alias("known_at"),
            pl.col("sentences").is_null().any().alias("_unread"),
            *(
                ((pl.col(column) * weight).sum() / weight.sum()).alias(name)
                for name, column in TONES.items()
            ),
        )
        .filter(~pl.col("_unread"))
        .with_columns(pl.col(name).fill_nan(0.0) for name in TONES)
        .select(EVENT_TONE_SCHEMA.keys())
        .cast(pl.Schema(EVENT_TONE_SCHEMA))
        .sort("event_id")
    )


def _event_tone(context: Context, partition: str) -> pl.DataFrame:
    corpus, moment = _parts(partition)
    tables = context.tables
    known = known_disclosures(
        tables.read("events", [corpus]), tables.read("disclosures", [corpus]), moment
    )
    accessions = set(known.get_column("accession").to_list())
    return event_tone(known, _of(context, "finbert_tone", accessions, FINBERT_TONE_SCHEMA))


EVENT_TONE = Step(
    name="event_tone",
    version="1",
    compute=_event_tone,
    partitions=lambda context: [
        content_partition(context.settings.corpus, moment) for moment in CONTENT_MOMENTS
    ],
    inputs=("events", "disclosures", "finbert_tone"),
    reads=lambda _, partition: {
        dataset: [_parts(partition)[0]] for dataset in ("events", "disclosures")
    },
    checks=(
        checks.schema(EVENT_TONE_SCHEMA),
        checks.not_null(*EVENT_TONE_SCHEMA),
        checks.unique("event_id"),
        checks.in_range("net_tone", -1.0, 1.0),
    ),
)

STEPS = (EVENT_CONTENT, EVENT_TONE)
