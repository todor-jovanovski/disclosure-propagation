"""Event filings and Events, with Day 0, the Announcement window and the Filing lag (spec 4.1-4.2).

`event_filings` holds every filer's 8-Ks that carry an Event item: Item 2.02 makes an Earnings
Event, and the items that are material by definition make a Material Event. Item 5.02 reports any
officer or director change, so an 8-K whose only Event item is 5.02 stays a candidate until a CEO
or CFO change is confirmed, and foreign private issuers' 6-Ks join once they are classified.

Timing uses the acceptance date in Eastern time, not EDGAR's filing date, which moves filings
accepted after 17:30 to the next business day. A disclosure whose stated date precedes acceptance
by one to four trading days, within the Form 8-K deadline, reached the market before its filing,
so its Day 0 is that date and its window runs through the first session after acceptance; Material
Events are timed from the Event date whenever the lag is within the deadline. A longer lag marks
the date as unreliable (filers sometimes enter the fiscal period's end), so Day 0 falls back to the
first session after acceptance.

An 8-K's cover states the date of the earliest event it reports, which for an earnings 8-K that
also reports another item, such as an agreement, an officer change or a shareholder vote, is
usually that item's date rather than the release's. `event_filings`, read from SEC's metadata
alone, therefore takes an earnings 8-K's cover date only when it reports nothing besides its
results, Regulation FD material and exhibits; the corpus's Events take the release date the
8-K's text states (`disclosures.earnings_release_date`) wherever it states one, as a 6-K's
dateline times it.

`events` holds the corpus's Events: the disclosures that are Events on their own, after
classification, with a Source's disclosures whose Announcement windows overlap merged into one
Event, so no reaction is counted twice. A merged Event starts at its earliest Day 0, ends with its
latest window, and is an Earnings Event if any of its disclosures is one.
"""

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Read, Step
from disprop.steps.disclosures import EARNINGS_ITEM, SIX_K_FORMS

# The items that come with a results release: the results, Regulation FD material and exhibits.
# The cover date of an earnings 8-K that reports any other item can be that item's.
RELEASE_ITEMS = [EARNINGS_ITEM, "7.01", "9.01"]
MATERIAL_ITEMS = {
    "1.03": "bankruptcy",
    "1.05": "cybersecurity_incident",
    "2.05": "exit_costs",
    "2.06": "impairment",
    "4.02": "non_reliance",
    "5.02": "officer_change",
}
# Form 8-K is due within four business days of the event it reports.
MAX_FILING_LAG = 4
EASTERN = "America/New_York"

TIMING_SCHEMA: dict[str, pl.DataType] = {
    "event_date": pl.Date(),
    "filing_lag": pl.Int32(),
    "day0": pl.Date(),
    "day0_basis": pl.String(),
    "window_end": pl.Date(),
}

EVENT_FILINGS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "event_class": pl.String(),
    "material_kinds": pl.List(pl.String()),
    "needs_classification": pl.Boolean(),
    "items": pl.List(pl.String()),
    "accepted_at": pl.Datetime("us", "UTC"),
    **TIMING_SCHEMA,
}

EVENTS_SCHEMA: dict[str, pl.DataType] = {
    # The accession of the Event's first disclosure.
    "event_id": pl.String(),
    "cik": pl.Int64(),
    "event_class": pl.String(),
    "material_kinds": pl.List(pl.String()),
    # The earliest stated date among its disclosures.
    "event_date": pl.Date(),
    # Trading days from the Event date to the first disclosure's acceptance; Release-moment
    # forecasts need zero, because otherwise the market could react before any filing.
    "filing_lag": pl.Int32(),
    "day0": pl.Date(),
    "day0_basis": pl.String(),
    "window_end": pl.Date(),
    # The first disclosure's acceptance, the Event's Knowledge time.
    "first_accepted_at": pl.Datetime("us", "UTC"),
    # Its disclosures in order of acceptance; each joins the Event when it is accepted.
    "accessions": pl.List(pl.String()),
}


def _ordinals(sessions: pl.DataFrame) -> pl.DataFrame:
    return sessions.sort("session").with_row_index("ordinal")


def _session_on_or_after(
    frame: pl.DataFrame, sessions: pl.DataFrame, date_column: str, prefix: str
) -> pl.DataFrame:
    """Add the first session on or after a date, and its ordinal, as `<prefix>_session`."""
    lookup = sessions.select(
        pl.col("session").alias(date_column),
        pl.col("session").alias(f"{prefix}_session"),
        pl.col("ordinal").cast(pl.Int32).alias(f"{prefix}_ordinal"),
    )
    return frame.sort(date_column).join_asof(lookup, on=date_column, strategy="forward")


def reacting_sessions(frame: pl.DataFrame, sessions: pl.DataFrame) -> pl.DataFrame:
    """Each row with `reacting`, the first session whose close comes after its `accepted_at`:
    the first session that could react to it."""
    closes = sessions.select("close_at", pl.col("session").alias("reacting"))
    return (
        frame.sort("accepted_at")
        .join_asof(
            closes,
            left_on="accepted_at",
            right_on="close_at",
            strategy="forward",
            allow_exact_matches=False,
        )
        .drop("close_at")
    )


def timed(frame: pl.DataFrame, sessions: pl.DataFrame) -> pl.DataFrame:
    """Add each disclosure's Event date, Filing lag, Day 0, its basis and its window's end.

    `frame` holds `accepted_at`, `event_class` and `stated_date`, the date the filer states for the
    occurrence or the release, which may be null; a stated date after acceptance is a filer error
    and falls back to the acceptance date.
    """
    sessions = _ordinals(sessions)
    dated = frame.with_columns(
        pl.col("accepted_at").dt.convert_time_zone(EASTERN).dt.date().alias("accepted_date")
    ).with_columns(
        pl.min_horizontal(pl.coalesce("stated_date", "accepted_date"), "accepted_date").alias(
            "event_date"
        )
    )
    dated = reacting_sessions(dated, sessions).rename({"reacting": "window_end"})
    dated = _session_on_or_after(dated, sessions, "event_date", "event")
    dated = _session_on_or_after(dated, sessions, "accepted_date", "accepted")
    lag = pl.col("accepted_ordinal") - pl.col("event_ordinal")
    from_event_date = (lag <= MAX_FILING_LAG) & ((pl.col("event_class") == "material") | (lag >= 1))
    return dated.with_columns(
        lag.alias("filing_lag"),
        pl.when(from_event_date)
        .then(pl.col("event_session"))
        .otherwise(pl.col("window_end"))
        .alias("day0"),
        pl.when(from_event_date)
        .then(pl.lit("event_date"))
        .otherwise(pl.lit("acceptance"))
        .alias("day0_basis"),
    ).drop(
        "accepted_date",
        "event_session",
        "event_ordinal",
        "accepted_session",
        "accepted_ordinal",
    )


def find_event_filings(filings: pl.DataFrame, sessions: pl.DataFrame) -> pl.DataFrame:
    candidates = (
        filings.filter(pl.col("form") == "8-K")
        .with_columns(
            pl.col("items")
            .list.eval(pl.element().replace_strict(MATERIAL_ITEMS, default=None).drop_nulls())
            .alias("material_kinds"),
            pl.col("items").list.contains(EARNINGS_ITEM).alias("is_earnings"),
        )
        .filter(pl.col("is_earnings") | (pl.col("material_kinds").list.len() > 0))
        .with_columns(
            pl.when("is_earnings")
            .then(pl.lit("earnings"))
            .otherwise(pl.lit("material"))
            .alias("event_class"),
            pl.when(
                ~pl.col("is_earnings")
                | (pl.col("items").list.set_difference(pl.lit(RELEASE_ITEMS)).list.len() == 0)
            )
            .then(pl.col("report_date"))
            .alias("stated_date"),
            (
                ~pl.col("is_earnings")
                & (pl.col("material_kinds") == pl.lit(["officer_change"], pl.List(pl.String)))
            ).alias("needs_classification"),
        )
    )
    return (
        timed(candidates, sessions)
        .select(EVENT_FILINGS_SCHEMA.keys())
        .cast(pl.Schema(EVENT_FILINGS_SCHEMA))
        .sort("accepted_at", "cik", "accession")
    )


def event_disclosures(
    event_filings: pl.DataFrame,
    screens: pl.DataFrame,
    classes: pl.DataFrame,
    sessions: pl.DataFrame,
) -> pl.DataFrame:
    """The disclosures that are Events on their own, each timed.

    `event_filings` holds the corpus's 8-K Event filings; `screens` its screened disclosures with
    the date each states for its release (`cik`, `accession`, `form`, `accepted_at`,
    `stated_date`), every 6-K among them; and `classes` the classifications, which every
    disclosure that needs one must have: an 8-K whose only Event item is 5.02 counts only as a CEO
    or CFO change, and a 6-K only when it releases new results or guidance. An earnings 8-K whose
    text states its release date is timed from it instead of from its metadata.
    """
    six_ks = screens.filter(pl.col("form").is_in(SIX_K_FORMS))
    confirmed = set(classes.filter(pl.col("is_event")).get_column("accession").to_list())
    classified = set(classes.get_column("accession").to_list())
    awaiting = event_filings.filter(pl.col("needs_classification")).get_column("accession")
    unclassified = (set(awaiting.to_list()) | set(six_ks.get_column("accession"))) - classified
    if unclassified:
        raise RuntimeError(f"{len(unclassified)} disclosures await classification; run it first")
    columns = ["cik", "accession", "event_class", "material_kinds", "accepted_at"]
    eight_ks = event_filings.filter(
        ~pl.col("needs_classification") | pl.col("accession").is_in(confirmed)
    ).select(*columns, *TIMING_SCHEMA)
    release_dates = screens.filter(
        ~pl.col("form").is_in(SIX_K_FORMS), pl.col("stated_date").is_not_null()
    ).select("accession", "stated_date")
    released = timed(
        eight_ks.filter(pl.col("event_class") == "earnings")
        .select(columns)
        .join(release_dates, on="accession"),
        sessions,
    ).select(eight_ks.columns)
    eight_ks = pl.concat([eight_ks.join(released, on=["cik", "accession"], how="anti"), released])
    six_k_events = timed(
        six_ks.filter(pl.col("accession").is_in(confirmed)).select(
            "cik",
            "accession",
            "accepted_at",
            "stated_date",
            pl.lit("earnings").alias("event_class"),
            pl.lit([], pl.List(pl.String)).alias("material_kinds"),
        ),
        sessions,
    ).drop("stated_date")
    return pl.concat([eight_ks, six_k_events.select(eight_ks.columns)], how="vertical_relaxed")


def merge_events(disclosures: pl.DataFrame, sessions: pl.DataFrame) -> pl.DataFrame:
    """One Event per run of a Source's disclosures whose Announcement windows overlap."""
    ordered = disclosures.sort("cik", "day0", "window_end", "accepted_at", "accession")
    previous_end = pl.col("window_end").cum_max().shift(1).over("cik")
    starts = ordered.with_columns(
        (previous_end.is_null() | (pl.col("day0") > previous_end)).alias("starts_event")
    )
    grouped = starts.with_columns(pl.col("starts_event").cum_sum().over("cik").alias("group"))
    by_acceptance = pl.col("accepted_at")
    merged = grouped.group_by("cik", "group").agg(
        pl.col("accession").sort_by(by_acceptance, "accession").first().alias("event_id"),
        pl.when((pl.col("event_class") == "earnings").any())
        .then(pl.lit("earnings"))
        .otherwise(pl.lit("material"))
        .alias("event_class"),
        pl.col("material_kinds")
        .list.explode(keep_nulls=False, empty_as_null=False)
        .unique()
        .sort()
        .alias("material_kinds"),
        pl.col("event_date").min(),
        pl.col("day0").min(),
        pl.col("day0_basis").sort_by("day0", "accepted_at").first(),
        pl.col("window_end").max(),
        pl.col("accepted_at").min().alias("first_accepted_at"),
        pl.col("accession").sort_by(by_acceptance, "accession").alias("accessions"),
    )
    ordinals = _ordinals(sessions)
    lagged = _session_on_or_after(
        merged.with_columns(
            pl.col("first_accepted_at")
            .dt.convert_time_zone(EASTERN)
            .dt.date()
            .alias("first_accepted_date")
        ),
        ordinals,
        "first_accepted_date",
        "accepted",
    )
    lagged = _session_on_or_after(lagged, ordinals, "event_date", "event")
    return (
        lagged.with_columns(
            (pl.col("accepted_ordinal") - pl.col("event_ordinal")).alias("filing_lag")
        )
        .select(EVENTS_SCHEMA.keys())
        .cast(pl.Schema(EVENTS_SCHEMA))
        .sort("first_accepted_at", "event_id")
    )


def known_filings(context: Context) -> pl.DataFrame:
    """The filings table and, after its snapshot, the filings the live pipeline has read."""
    filings = context.tables.read("filings")
    live_partitions = context.tables.partitions("live_filings")
    if not live_partitions:
        return filings
    live = (
        context.tables.read("live_filings", live_partitions)
        .select(filings.columns)
        .join(filings, on=["cik", "accession"], how="anti")
    )
    return pl.concat([filings, live])


def _event_filings(context: Context, _: str) -> pl.DataFrame:
    return find_event_filings(known_filings(context), context.tables.read("sessions"))


def event_disclosure_accessions(context: Context, *, earnings_only: bool = False) -> list[str]:
    """The corpus's disclosures that are Events on their own, as far as they are classified.

    An 8-K with Item 2.02 or another item material by definition is one, and an 8-K whose only
    Event item is 5.02 or a 6-K is one once its classification confirms it.
    """
    disclosures = context.tables.read("disclosures", [context.settings.corpus])
    if earnings_only:
        disclosures = disclosures.filter(
            (pl.col("event_class") == "earnings") | pl.col("form").is_in(SIX_K_FORMS)
        )
    unconditional = disclosures.filter(~pl.col("needs_classification")).get_column("accession")
    awaiting = set(disclosures.filter(pl.col("needs_classification")).get_column("accession"))
    classified = [
        accession for accession in context.tables.partitions("disclosure_classes")
        if accession in awaiting
    ]  # fmt: skip
    confirmed = (
        context.tables.read("disclosure_classes", classified)
        .filter(pl.col("is_event"))
        .get_column("accession")
        .to_list()
        if classified
        else []
    )
    return sorted(unconditional.to_list() + confirmed)


def _read_some(
    context: Context, dataset: str, partitions: list[str], schema: dict[str, pl.DataType]
) -> pl.DataFrame:
    """Some partitions of a dataset, or an empty frame when there are none."""
    if not partitions:
        return pl.DataFrame(schema=schema)
    return context.tables.read(dataset, partitions).select(schema.keys())


# What `corpus_event_disclosures` reads, which a step that calls it declares.
EVENT_DISCLOSURE_INPUTS = (
    "disclosures",
    "event_filings",
    "disclosure_screens",
    "disclosure_classes",
    "sessions",
)


def event_disclosure_reads(_: Context, corpus: str) -> dict[str, Read]:
    return {"disclosures": [corpus]}


def corpus_event_disclosures(context: Context, corpus: str) -> pl.DataFrame:
    """The corpus's disclosures that are Events on their own, each timed as it states."""
    disclosures = context.tables.read("disclosures", [corpus])
    # A joint filing is in event_filings under each of its filers; the corpus counts it for one.
    event_filings = context.tables.read("event_filings").join(
        disclosures.select("cik", "accession"), on=["cik", "accession"], how="semi"
    )
    six_k_accessions = (
        disclosures.filter(pl.col("form").is_in(SIX_K_FORMS)).get_column("accession").to_list()
    )
    # 6-Ks and earnings 8-Ks are timed from the release date their text states.
    earnings_accessions = (
        event_filings.filter(pl.col("event_class") == "earnings").get_column("accession").to_list()
    )
    stating = set(six_k_accessions) | set(earnings_accessions)
    unscreened = stating - set(context.tables.partitions("disclosure_screens"))
    if unscreened:
        raise RuntimeError(
            f"{len(unscreened)} disclosures await their screens; run disclosure_screens first"
        )
    screens = _read_some(
        context,
        "disclosure_screens",
        sorted(stating),
        {
            "cik": pl.Int64(),
            "accession": pl.String(),
            "form": pl.String(),
            "accepted_at": pl.Datetime("us", "UTC"),
            "stated_date": pl.Date(),
        },
    )
    awaiting = set(six_k_accessions) | set(
        event_filings.filter(pl.col("needs_classification")).get_column("accession").to_list()
    )
    classified = [
        accession for accession in context.tables.partitions("disclosure_classes")
        if accession in awaiting
    ]  # fmt: skip
    classes = _read_some(
        context,
        "disclosure_classes",
        classified,
        {"accession": pl.String(), "is_event": pl.Boolean()},
    )
    return event_disclosures(event_filings, screens, classes, context.tables.read("sessions"))


def _events(context: Context, corpus: str) -> pl.DataFrame:
    return merge_events(corpus_event_disclosures(context, corpus), context.tables.read("sessions"))


EVENT_FILINGS = Step(
    name="event_filings",
    version="2",
    compute=_event_filings,
    partitions=lambda _: ["all"],
    inputs=("filings", "live_filings", "sessions"),
    checks=(
        checks.schema(EVENT_FILINGS_SCHEMA),
        checks.not_null("cik", "accession", "accepted_at", "event_date", "day0", "window_end"),
        checks.unique("cik", "accession"),
        checks.in_range("filing_lag", 0),
    ),
)

EVENTS = Step(
    name="events",
    version="3",
    compute=_events,
    partitions=lambda context: [context.settings.corpus],
    inputs=EVENT_DISCLOSURE_INPUTS,
    reads=event_disclosure_reads,
    checks=(
        checks.schema(EVENTS_SCHEMA),
        checks.not_null("event_id", "cik", "event_date", "day0", "window_end", "accessions"),
        checks.unique("event_id"),
        checks.in_range("filing_lag", 0),
    ),
)

STEPS = (EVENT_FILINGS, EVENTS)
