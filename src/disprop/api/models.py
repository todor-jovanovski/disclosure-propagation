"""The API's response and request bodies, from which the TypeScript client's types are generated.

Names follow the glossary in CONTEXT.md. Returns are fractions (0.012 is 1.2%).
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from disprop.extraction import (
    CustomerDependency,
    Flow,
    Prominence,
    ShareOf,
    Specificity,
    SupplierDependency,
    UnnamedRole,
)
from disprop.extraction import Role as LinkRole
from disprop.figures import (
    FigureItem,
    FigurePeriod,
    GuidanceStatus,
    GuidedItem,
    ReleaseKind,
    Scale,
)
from disprop.novelty import Novelty
from disprop.statements import (
    Channel,
    ControlSubtype,
    CounterpartyRole,
    Magnitude,
    QuantityDirection,
    Scope,
    Timing,
    Tone,
)

EventClass = Literal["earnings", "material"]
Membership = Literal["holding", "watchlist"]
# How a company on the calendar relates to the user's: held, watched, linked to one of those by a
# Link, or moving with one of those.
Relation = Literal["holding", "watchlist", "linked", "moves_with"]
# How an update's company relates to the user's: held, watched, or linked to a holding.
UpdateRelation = Literal["holding", "watchlist", "linked"]


class ApiModel(BaseModel):
    # Responses always carry every field, so the generated client types none as optional.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class Company(ApiModel):
    cik: int
    # As of the response's moment: tickers and names change.
    symbol: str | None
    name: str | None


class Range(ApiModel):
    """A two-sided range for the return over the coming trading days."""

    # Baseline ranges until the Predictive track is frozen, Impact ranges after (spec 16.3).
    kind: Literal["baseline", "impact"]
    horizon_days: int
    coverage: float
    lower: float
    upper: float
    # The Expected impact; a Baseline range has none.
    expected: float | None = None


class Price(ApiModel):
    session: date
    close: float


class PriceHistory(ApiModel):
    """A company's closes over past sessions, adjusted for the splits and distributions since, so
    that the latest is its actual close: price context, never an Event's reaction."""

    as_of: datetime
    company: Company
    closes: list[Price]


class UpcomingEvent(ApiModel):
    """A Source's next Earnings Event."""

    company: Company
    # The day the disclosure is expected, before or after that session.
    release_date: date
    # Estimated from the firm's reporting history rather than taken from a calendar (ADR-0019).
    estimated: bool


class Disclosure(ApiModel):
    accession: str
    form: str
    accepted_at: datetime
    # An 8-K's items; a 6-K has none.
    items: list[str]
    url: str


class Event(ApiModel):
    event_id: str
    company: Company
    event_class: EventClass
    material_kinds: list[str]
    event_date: date
    day0: date
    window_end: date
    # The first disclosure's acceptance, the Event's Knowledge time.
    first_accepted_at: datetime
    # The disclosures known at the response's moment, in order of acceptance.
    disclosures: list[Disclosure]


class Partner(ApiModel):
    """A firm whose returns move with another's: the return-correlation baseline network, which
    says nothing about how a disclosure spreads."""

    company: Company
    correlation: float
    # The session whose trailing returns the correlation was measured on.
    measured_on: date


class LinkEvidence(ApiModel):
    """One annual report's statement of a Link, with its Verified quotes."""

    discloser: Company
    accession: str
    accepted_at: datetime
    url: str
    quotes: list[str]


class Link(ApiModel):
    """A Link seen from one of its firms: the other firm, by its role toward that one."""

    role: LinkRole
    # The other firm when it is a Listed firm; an External entity has no CIK.
    company: Company | None
    name: str
    # The start of its current Validity period.
    since: datetime
    # Its attributes as each firm's latest report known at the moment states them (spec 5.6).
    flow: Flow
    revenue_share: float | None
    supplier_dependency: SupplierDependency
    customer_dependency: CustomerDependency
    specificity: Specificity
    prominence: Prominence
    # How strongly it ties its firms, from 0 to 1, by the Dependency its filings state.
    weight: float
    # The reports of its current Validity period known at the moment, latest first.
    evidence: list[LinkEvidence]


class UnnamedDependency(ApiModel):
    """A disclosed reliance on a counterparty whose identity is not disclosed."""

    role: UnnamedRole
    label: str
    share: float | None
    share_of: ShareOf
    quote: str
    accession: str
    accepted_at: datetime
    url: str


class CompanyNetwork(ApiModel):
    # Whether the company's own annual reports are read for Links; other firms' reports can link
    # it either way.
    reports_read: bool
    links: list[Link]
    # From its latest annual report read, renewed within 15 months like a Link.
    unnamed_dependencies: list[UnnamedDependency]
    # Recent Events at its linked Listed firms, latest first.
    linked_events: list[Event]


class StatementCounterparty(ApiModel):
    name: str
    role: CounterpartyRole
    # The Listed firm the name was resolved to, if any.
    company: Company | None


class ShockStatement(ApiModel):
    """One economic claim of a disclosure, typed, with its Verified quote (spec 6.3)."""

    accession: str
    channel: Channel
    subject: str
    quantity_direction: QuantityDirection
    tone: Tone
    scope: Scope
    timing: Timing
    magnitude: Magnitude
    stated_change: str | None
    control_subtype: ControlSubtype
    # Null until every disclosure of the Event it was judged with is known.
    novelty: Novelty | None
    # The quote as filed; still masked, with placeholders such as "[Company]", when the filing did
    # not read it back.
    quote: str
    masked: bool
    counterparties: list[StatementCounterparty]


class ReportedFigure(ApiModel):
    accession: str
    item: FigureItem
    period: FigurePeriod
    period_end: date | None
    value_text: str
    value: float | None
    scale: Scale
    currency: str


class Guidance(ApiModel):
    accession: str
    item: GuidedItem
    label: str
    horizon: str
    horizon_end: date | None
    status: GuidanceStatus
    low_text: str | None
    high_text: str | None
    low: float | None
    high: float | None
    scale: Scale
    currency: str
    percent: bool


class ShockCard(ApiModel):
    """An Event's content as known at the moment: its Release kind, Shock statements, Reported
    figures and guidance, from the disclosures read so far."""

    release_kind: ReleaseKind | None
    statements: list[ShockStatement]
    figures: list[ReportedFigure]
    guidance: list[Guidance]


class Target(ApiModel):
    """A firm linked to an Event's Source that traded at the latest session, by its role toward
    the Source."""

    link: Link
    ranges: list[Range]
    range_note: str | None


class Position(ApiModel):
    cik: int
    shares: float = Field(gt=0)


class Holdings(ApiModel):
    """The user's holdings with share counts and the watched companies."""

    holdings: list[Position]
    watchlist: list[int]


class PortfolioEntry(ApiModel):
    company: Company
    relation: Membership
    shares: float | None
    price: Price | None
    value: float | None
    weight: float | None
    ranges: list[Range]
    # Why a range is missing, when it is.
    range_note: str | None
    next_event: UpcomingEvent | None


class Portfolio(ApiModel):
    as_of: datetime
    # The latest session closed at the moment, whose prices the values use.
    session: date | None
    value: float | None
    entries: list[PortfolioEntry]
    ranges: list[Range]
    range_note: str | None


class PortfolioValue(ApiModel):
    session: date
    value: float


class PortfolioHistory(ApiModel):
    """What today's holdings were worth at past closes, adjusted as in a PriceHistory."""

    as_of: datetime
    values: list[PortfolioValue]
    # Which holdings are left out, when some are.
    note: str | None


class CalendarEntry(ApiModel):
    event: UpcomingEvent
    relation: Relation
    # For "linked" and "moves_with", the holding or watched company it is linked to or moves with.
    via: Company | None = None
    # For "linked", its role toward that company.
    role: LinkRole | None = None


class Calendar(ApiModel):
    as_of: datetime
    sessions: list[date]
    entries: list[CalendarEntry]
    # The portfolio's range over the calendar's sessions.
    ranges: list[Range]
    range_note: str | None


class Headline(ApiModel):
    """A news headline about a company, a Context feed: shown in the app, never a model input."""

    published_at: datetime
    headline: str
    summary: str | None
    url: str | None
    source: str | None


class CompanyDetail(ApiModel):
    as_of: datetime
    company: Company
    industry: str | None
    price: Price | None
    ranges: list[Range]
    range_note: str | None
    next_event: UpcomingEvent | None
    recent_events: list[Event]
    # Null until the company network is published.
    network: CompanyNetwork | None
    moves_with: list[Partner]
    # The latest headlines about the company known at the moment, newest first; Alpaca's news
    # begins on 29 April 2026.
    headlines: list[Headline]


class EventDetail(ApiModel):
    as_of: datetime
    event: Event
    # Null until one of the Event's disclosures has been read for Shock statements.
    shock_card: ShockCard | None
    # The Source's linked Listed firms; null until the company network is published.
    targets: list[Target] | None
    moves_with: list[Partner]
    # Headlines about the Source from the close before its Announcement window through the
    # window's close, as known at the moment, newest first.
    headlines: list[Headline]


class Urgency(ApiModel):
    """How much an update matters to the user now (spec 16.2). Until the Predictive track is
    frozen it is a Baseline Urgency: the share of the portfolio's 1-day Baseline range that the
    update's company can move, halved for every 12 hours until the next session opens."""

    kind: Literal["baseline"]
    value: float
    # The share of the portfolio's 1-day 80% Baseline range the company can move: a holding's
    # weight times its own range over the portfolio's; a watched company's as if it were held at
    # an equal weight; a linked company's through each holding it is linked to, by the Link's
    # weight.
    exposure: float
    # Hours until the next session opens, 0 during one; null when none is scheduled.
    hours_to_session: float | None


class Update(ApiModel):
    """Something new for the user: a disclosure that is an Event on its own, at a held or
    watched company or at a company linked to a holding."""

    update_id: str
    kind: Literal["release"]
    at: datetime
    relation: UpdateRelation
    # For "linked", the holding it is most strongly linked to, and its role toward that holding.
    via: Company | None = None
    role: LinkRole | None = None
    urgency: Urgency
    event: Event


class Updates(ApiModel):
    as_of: datetime
    updates: list[Update]


class Serving(ApiModel):
    published_at: datetime
    code_commit: str | None
    code_dirty: bool


class LiveStatus(ApiModel):
    """The live pipeline's latest poll of EDGAR and its latest push (spec 15)."""

    polled_at: datetime | None
    pushed_at: datetime | None
    # Why the latest cycle failed, if it did.
    error: str | None
    # Why the latest push reached no device, as Expo answered or its receipts said, if it did.
    push_error: str | None


class Status(ApiModel):
    api_version: str
    serving: Serving
    # The latest session with prices and the latest filing acceptance in the published data.
    prices_through: date | None
    filings_through: datetime | None
    # None until the live pipeline runs.
    live: LiveStatus | None
    notes: list[str]


class Device(ApiModel):
    """A device whose app receives pushes: silent ones that wake it to check for updates."""

    push_token: str = Field(min_length=1, max_length=4096)
    platform: Literal["ios", "android"]
