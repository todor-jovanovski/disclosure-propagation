"""What earlier Events did to a firm, as features of the next one (spec 11.2).

For every Event and each firm whose outcome is forecast: the firm's own past reactions as a Source,
the mean size of its last eight, about two years of quarterly results; and, for a Target, its past
Transfer from the same Source over their last eight Events, signed and in size. An earlier Event
counts once the close of its Announcement window lies before the later one's cutoff, since its
reaction is complete, and known, only then. Past Transfer keeps to what Transfer is estimated on:
qualified Targets without an Event of their own in the window.

These features are outcomes, so nothing here runs on the store before the Pre-registration tag.
"""

import polars as pl

from disprop import checks
from disprop.forecast.features import latest_known
from disprop.forecast.tasks import SOURCE_ROLE, TARGET_ROLES
from disprop.pipeline import Context, Read, Step
from disprop.preregistration import require_frozen

# Events a firm's or a pair's past is averaged over.
PAST_EVENTS = 8

PAST_OUTCOMES_SCHEMA: dict[str, pl.DataType] = {
    "event_id": pl.String(),
    "cik": pl.Int64(),
    "role": pl.String(),
    "cutoff": pl.Datetime("us", "UTC"),
    # The close of the latest Announcement window counted.
    "known_at": pl.Datetime("us", "UTC"),
    # The mean absolute Source reaction over the firm's own last Events, and how many there were.
    "past_reaction": pl.Float64(),
    "past_reactions": pl.Int32(),
    # The Target's Transfer from this Source over their last Events: mean, mean absolute, number.
    "past_transfer": pl.Float64(),
    "past_transfer_size": pl.Float64(),
    "past_transfers": pl.Int32(),
    # The mean Transfer from this Source to the Target's SIC three-digit industry over its last
    # Events that had a Target there: what the baseline of industry peers forecasts.
    "industry_transfer": pl.Float64(),
}


def _history(moves: pl.DataFrame, by: list[str], names: dict[str, pl.Expr]) -> pl.DataFrame:
    """The rolling measures `names` over each key's last Events, as of each Event's close.

    `moves` holds the key columns, `known_at` (when the move was complete) and `move`.
    """
    ordered = moves.sort(*by, "known_at")
    return ordered.select(
        *by,
        "known_at",
        *(
            expression.rolling_mean(PAST_EVENTS, min_samples=1).over(by).alias(name)
            for name, expression in names.items()
        ),
        pl.int_range(1, pl.len() + 1).over(by).clip(upper_bound=PAST_EVENTS).alias("events"),
    )


def past_outcomes(
    outcomes: pl.DataFrame,
    events: pl.DataFrame,
    own_events: pl.DataFrame,
    industries: pl.DataFrame,
) -> pl.DataFrame:
    """The past of every Source and Target in `outcomes` at each of their Events.

    `events` holds each Event's `event_id`, `source_cik`, `cutoff` and `closed_at` (the close of
    its Announcement window); `own_events` which Targets had an Event of their own in the window
    (`event_id`, `cik`, `own_event`); `industries` each firm's industry on the Events' Day 0
    (`event_id`, `cik`, `sic3`).
    """
    measured = outcomes.filter(
        pl.col("role").is_in([SOURCE_ROLE, *TARGET_ROLES]), pl.col("announcement_car").is_not_null()
    ).join(events, on="event_id")
    move = pl.col("announcement_car")
    reactions = measured.filter(pl.col("role") == SOURCE_ROLE).select(
        "cik", pl.col("closed_at").alias("known_at"), move.alias("move")
    )
    transfers = (
        measured.filter(pl.col("role") != SOURCE_ROLE, pl.col("qualified"))
        .join(own_events.filter(~pl.col("own_event")), on=["event_id", "cik"], how="semi")
        # A Target linked in two roles moved once.
        .unique(["event_id", "cik"])
        .join(industries, on=["event_id", "cik"], how="left")
        .select(
            "event_id",
            "source_cik",
            "cik",
            "sic3",
            pl.col("closed_at").alias("known_at"),
            move.alias("move"),
        )
    )
    # One move per Event and industry, so an Event with many Targets there counts once.
    industry_moves = (
        transfers.filter(pl.col("sic3").is_not_null())
        .group_by("event_id", "source_cik", "sic3", "known_at")
        .agg(pl.col("move").mean())
    )
    rows = (
        outcomes.filter(pl.col("role").is_in([SOURCE_ROLE, *TARGET_ROLES]))
        .select("event_id", "cik", "role")
        .join(events.select("event_id", "source_cik", "cutoff"), on="event_id")
        .join(industries, on=["event_id", "cik"], how="left")
    )
    size = pl.col("move").abs()
    own = _history(reactions, ["cik"], {"past_reaction": size})
    with_own = latest_known(
        rows, own.rename({"events": "past_reactions"}), "cutoff", ["cik"], "reaction"
    )
    pair = _history(
        transfers,
        ["source_cik", "cik"],
        {"past_transfer": pl.col("move"), "past_transfer_size": size},
    )
    # A Source's own row has no Transfer from itself, so it finds none.
    with_pair = latest_known(
        with_own, pair.rename({"events": "past_transfers"}), "cutoff", ["source_cik", "cik"], "pair"
    )
    industry = _history(
        industry_moves, ["source_cik", "sic3"], {"industry_transfer": pl.col("move")}
    )
    with_industry = latest_known(
        with_pair, industry.drop("events"), "cutoff", ["source_cik", "sic3"], "industry"
    ).with_columns(
        # A Source is no Target of its own.
        pl.when(pl.col("role") != SOURCE_ROLE).then(pl.col(name)).alias(name)
        for name in ("industry_transfer", "known_at_industry")
    )
    return (
        with_industry.with_columns(
            pl.max_horizontal("known_at_reaction", "known_at_pair", "known_at_industry").alias(
                "known_at"
            ),
            pl.col("past_reactions", "past_transfers").fill_null(0),
        )
        .select(PAST_OUTCOMES_SCHEMA.keys())
        .cast(pl.Schema(PAST_OUTCOMES_SCHEMA))
        .sort("event_id", "cik", "role")
    )


def past_inputs(
    context: Context, corpus: str
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """What `past_outcomes` reads of a corpus: its outcomes, its Events with their cutoffs and
    windows' closes, which Targets had an Event of their own, and every measured firm's industry."""
    tables = context.tables
    closes = tables.read("sessions", columns=["session", "close_at"])
    events = (
        tables.read("events", [corpus], ["event_id", "cik", "window_end"])
        .rename({"cik": "source_cik"})
        .join(tables.read("event_features", [corpus], ["event_id", "cutoff"]), on="event_id")
        .join(closes.rename({"session": "window_end", "close_at": "closed_at"}), on="window_end")
        .select("event_id", "source_cik", "cutoff", "closed_at")
    )
    return (
        tables.read("outcomes", [corpus]),
        events,
        tables.read("event_pairs", [corpus], ["event_id", "cik", "own_event"]),
        _industries(context, corpus),
    )


def _past_outcomes(context: Context, corpus: str) -> pl.DataFrame:
    require_frozen()
    return past_outcomes(*past_inputs(context, corpus))


def _industries(context: Context, corpus: str) -> pl.DataFrame:
    """The SIC three-digit industry on Day 0 of every firm an Event of the corpus measures."""
    tables = context.tables
    measured = tables.read("outcomes", [corpus], ["event_id", "cik"]).unique()
    codes = tables.read("universe", columns=("session", "cik", "sic"))
    return (
        measured.join(tables.read("events", [corpus], ["event_id", "day0"]), on="event_id")
        .join(codes, left_on=["day0", "cik"], right_on=["session", "cik"])
        .select("event_id", "cik", pl.col("sic").str.slice(0, 3).alias("sic3"))
    )


def _reads(_: Context, corpus: str) -> dict[str, Read]:
    return {
        "outcomes": [corpus],
        "events": [corpus],
        "event_pairs": [corpus],
        "event_features": [corpus],
    }


PAST_OUTCOMES = Step(
    name="past_outcomes",
    version="1",
    compute=_past_outcomes,
    partitions=lambda context: [context.settings.corpus],
    inputs=("outcomes", "events", "event_pairs", "event_features", "universe", "sessions"),
    reads=_reads,
    checks=(
        checks.schema(PAST_OUTCOMES_SCHEMA),
        checks.not_null("event_id", "cik", "role", "cutoff", "past_reactions", "past_transfers"),
        checks.unique("event_id", "cik", "role"),
        checks.knowledge_before("known_at", "cutoff"),
    ),
)

STEPS = (PAST_OUTCOMES,)
