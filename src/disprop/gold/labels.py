"""The author's labels of each Gold set component, and the record each one is kept as.

The values of each field are the Research model tasks' own, so labels and model outputs compare
field by field; the rules for choosing them are in the annotation guide (docs/annotation-guide.md),
which the labeling tool shows next to each field. A label is kept as one line of its component's
file under `gold/labels`, never edited: a correction is a later line for the same item, and the
latest line counts.
"""

from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from disprop.extraction import (
    CustomerDependency,
    Flow,
    Prominence,
    Role,
    ShareOf,
    Specificity,
    SupplierDependency,
    UnnamedRole,
)
from disprop.figures import ReleaseKind
from disprop.novelty import Novelty
from disprop.statements import (
    Channel,
    ControlSubtype,
    Magnitude,
    QuantityDirection,
    Scope,
    Timing,
    Tone,
)

NOT_APPLICABLE = "not_applicable"
# Channels whose quantity has no direction (spec 6.3).
WITHOUT_DIRECTION = frozenset({"corporate_control", "reporting_integrity", "idiosyncratic"})


class Label(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field("", description="Anything the label leaves unsaid, such as a doubt.")


class Relationship(BaseModel):
    """A Link record as the author reads it from one passage."""

    model_config = ConfigDict(extra="forbid")

    counterparty: str
    role: Role
    quote: str
    flow: Flow
    revenue_share: float | None = None
    supplier_dependency: SupplierDependency
    customer_dependency: CustomerDependency
    specificity: Specificity
    prominence: Prominence

    @model_validator(mode="after")
    def _attributes_fit_the_role(self) -> Self:
        supply = (self.flow, self.supplier_dependency, self.customer_dependency, self.specificity)
        if self.role == "competitor":
            if any(value != NOT_APPLICABLE for value in supply) or self.revenue_share is not None:
                raise ValueError("a competitor's Supply attributes are not_applicable")
            if self.prominence == NOT_APPLICABLE:
                raise ValueError("a competitor is principal or listed")
        elif self.prominence != NOT_APPLICABLE or NOT_APPLICABLE in supply:
            raise ValueError("a customer's or supplier's prominence alone is not_applicable")
        return self


class UnnamedDependency(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: UnnamedRole
    label: str
    quote: str
    share: float | None = None
    share_of: ShareOf


class RejectedRecord(BaseModel):
    """A Link record a candidate found in the passage, which the author judged it not to state."""

    model_config = ConfigDict(extra="forbid")

    counterparty: str
    role: Role


class PassageLabel(Label):
    """Every relationship one annual-report passage states; empty lists mean it states none."""

    relationships: list[Relationship] = []
    unnamed_dependencies: list[UnnamedDependency] = []
    rejected: list[RejectedRecord] = []


class SixKLabel(Label):
    releases_results_or_guidance: bool
    quote: str = ""

    @model_validator(mode="after")
    def _quoted(self) -> Self:
        _require_quote(self.releases_results_or_guidance, self.quote)
        return self


class OfficerChangeLabel(Label):
    officer_change: bool
    quote: str = ""

    @model_validator(mode="after")
    def _quoted(self) -> Self:
        _require_quote(self.officer_change, self.quote)
        return self


def _require_quote(decision: bool, quote: str) -> None:
    if decision and not quote.strip():
        raise ValueError("a yes needs the sentence it rests on as its quote")


def _check_channel(
    channel: Channel, direction: QuantityDirection, control_subtype: ControlSubtype
) -> None:
    if (channel in WITHOUT_DIRECTION) != (direction == NOT_APPLICABLE):
        raise ValueError(
            "Corporate control, Reporting integrity and Idiosyncratic claims, and only they, have "
            "no Quantity direction"
        )
    if (channel == "corporate_control") != (control_subtype != NOT_APPLICABLE):
        raise ValueError("Corporate control claims, and only they, have a subtype")


class ChannelEntry(BaseModel):
    """One Channel of a disclosure in one direction, scope and timing, with its Novelty."""

    model_config = ConfigDict(extra="forbid")

    channel: Channel
    quantity_direction: QuantityDirection
    scope: Scope
    timing: Timing
    novelty: Novelty
    control_subtype: ControlSubtype = "not_applicable"
    quote: str

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        _check_channel(self.channel, self.quantity_direction, self.control_subtype)
        return self


class ShockCardLabel(Label):
    """What a disclosure says, per Channel; a 6-K or 5.02 filing first needs to be an Event."""

    is_event: bool
    release_kind: ReleaseKind | Literal["not_applicable"]
    entries: list[ChannelEntry] = []

    @model_validator(mode="after")
    def _only_events_have_content(self) -> Self:
        if not self.is_event and (self.entries or self.release_kind != NOT_APPLICABLE):
            raise ValueError("a disclosure that is not an Event has no entries or Release kind")
        return self


class LinkAuditLabel(Label):
    """The relationships a passage states with one counterparty, read without the record's
    fields, and the company it is."""

    relationships: list[Relationship] = []
    # The counterparty's CIK, or "external" for an External entity; empty when unsure.
    entity: str = ""


class StatementAuditLabel(Label):
    """One quoted claim typed by the author without the Research model's fields."""

    is_statement: bool
    channel: Channel | None = None
    quantity_direction: QuantityDirection | None = None
    tone: Tone | None = None
    scope: Scope | None = None
    timing: Timing | None = None
    magnitude: Magnitude | None = None
    control_subtype: ControlSubtype = "not_applicable"

    @model_validator(mode="after")
    def _typed_when_a_statement(self) -> Self:
        typed = (
            self.channel,
            self.quantity_direction,
            self.tone,
            self.scope,
            self.timing,
            self.magnitude,
        )
        if not self.is_statement:
            if any(value is not None for value in typed):
                raise ValueError("a quote that states no claim is not typed")
            return self
        if self.channel is None or self.quantity_direction is None or None in typed:
            raise ValueError("a statement needs every field")
        _check_channel(self.channel, self.quantity_direction, self.control_subtype)
        return self


LABELS: dict[str, type[Label]] = {
    "annual_reports": PassageLabel,
    "six_k": SixKLabel,
    "officer_change": OfficerChangeLabel,
    "shock_cards": ShockCardLabel,
    "link_audit": LinkAuditLabel,
    "statement_audit": StatementAuditLabel,
}


class Prefill(BaseModel):
    """What was shown as the pre-fill: its model and a digest of the output."""

    model_config = ConfigDict(extra="forbid")

    model: str
    digest: str


class LabelRecord(BaseModel):
    """One saved label: a line of its component's file."""

    model_config = ConfigDict(extra="forbid")

    item: str
    labeled_at: datetime
    # Seconds the item was open before this save.
    seconds: int
    blind: bool
    # None for blind items, and for items whose pre-fill had not run.
    prefill: Prefill | None
    # A digest of the annotation guide as it was when the label was saved.
    guide: str
    label: dict[str, Any]
