"""The API's response and request bodies, from which the TypeScript client's types are generated.

Names follow the glossary in CONTEXT.md. Returns are fractions (0.012 is 1.2%).
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EventClass = Literal["earnings", "material"]
Membership = Literal["holding", "watchlist"]
# How a company on the calendar relates to the user's: held, watched, or moving with one of those.
Relation = Literal["holding", "watchlist", "moves_with"]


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
    accepted_at: datetime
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
    # For "moves_with", the holding or watched company it moves with.
    via: Company | None = None


class Calendar(ApiModel):
    as_of: datetime
    sessions: list[date]
    entries: list[CalendarEntry]
    # The portfolio's range over the calendar's sessions.
    ranges: list[Range]
    range_note: str | None


class CompanyDetail(ApiModel):
    as_of: datetime
    company: Company
    industry: str | None
    price: Price | None
    ranges: list[Range]
    range_note: str | None
    next_event: UpcomingEvent | None
    recent_events: list[Event]
    moves_with: list[Partner]


class EventDetail(ApiModel):
    as_of: datetime
    event: Event
    moves_with: list[Partner]


class Update(ApiModel):
    """Something new for the user: for now a Release at a held or watched company."""

    update_id: str
    kind: Literal["release"]
    at: datetime
    relation: Membership
    event: Event


class Updates(ApiModel):
    as_of: datetime
    updates: list[Update]


class Serving(ApiModel):
    published_at: datetime
    code_commit: str | None
    code_dirty: bool


class Status(ApiModel):
    api_version: str
    serving: Serving
    # The latest session with prices and the latest filing acceptance in the published data.
    prices_through: date | None
    filings_through: datetime | None
    notes: list[str]
