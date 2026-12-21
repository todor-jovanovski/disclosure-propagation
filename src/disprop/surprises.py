"""Surprise measures: SUE, revenue surprise and guidance change (spec 6.4).

SUE is the change in GAAP diluted EPS from the same quarter a year earlier, divided by the standard
deviation of that change over the prior eight quarters, of which at least six must be known
(Bernard and Thomas 1990; Livnat and Mendenhall 2006); revenue surprise is the same construction on
revenue (Jegadeesh and Livnat 2006). The current quarter comes from the disclosure's Reported
figures. Each earlier quarter is taken as known before the disclosure: from the latest XBRL fact
filed for it; else from the Reported figures of its own release, which supply the fourth quarters
that most filers never tag and every quarter of a foreign private issuer, which tags only its
years; else, for a fourth quarter, from its year's fact less the year's first nine months. Earlier
per-share values are restated for the splits and stock dividends since they were reported, as a
filing restates them. Revenue comes from the XBRL concept whose value matched the Source's own
release of an earlier quarter, so that history and release measure the same revenue, else from the
concept that reports most of the history, and from any other concept that agrees with it wherever
both report a quarter. A release that states the quarter in several currencies (per share and per
ADS) is read in the currency its history has most of.

Guidance change is the new guidance midpoint less the prior one, over the prior one's absolute value
(Hand, Laurion, Lawrence and Martin 2022), against the Source's latest earlier guidance for the same
item, fiscal period and fiscal year; guidance that has none, or whose prior guidance was withdrawn,
is initiated.
"""

import math
import re
import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from disprop.figures import PERIOD_DAYS, Fact, tolerance
from disprop.sources.edgar import EASTERN

# A seasonal change needs its quarter and the same quarter a year earlier; SUE needs at least six
# of the eight before the current one.
CHANGES = 8
MIN_CHANGES = 6
# Each item's XBRL concepts in order of preference.
EPS_CONCEPTS = (
    "EarningsPerShareDiluted",
    "EarningsPerShareBasicAndDiluted",
    "DilutedEarningsLossPerShare",
)
REVENUE_CONCEPTS = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
    "RevenuesNetOfInterestExpense",
    "Revenue",
    "RevenueFromContractsWithCustomers",
    "SalesRevenueGoodsNet",
    "SalesRevenueServicesNet",
)
# How closely two revenue concepts must agree to be read as one.
AGREEMENT = 0.001
MEASURES = {"eps_diluted_gaap": "sue", "revenue": "revenue_surprise"}


def quarter_index(period_end: date) -> int:
    """A quarter's place in time, in months: a year earlier is 12 less, the quarter before 3 less.

    52- and 53-week fiscal periods end within a few days of a month's end, so the month after the
    middle of the following month numbers them alike every year.
    """
    shifted = period_end + timedelta(days=15)
    return shifted.year * 12 + shifted.month


def eastern_day(moment: datetime) -> date:
    """The US Eastern date of a moment, as EDGAR dates filings and sessions are dated."""
    return moment.astimezone(EASTERN).date()


def _lasts(fact: Fact, kind: str) -> bool:
    low, high = PERIOD_DAYS[kind]
    return (
        fact.period_start is not None and low <= (fact.period_end - fact.period_start).days <= high
    )


@dataclass(frozen=True)
class ReleaseFigure:
    """A verified Reported figure of one of the Source's releases."""

    accession: str
    accepted: datetime
    item: str
    period: str
    period_end: date
    value: float
    value_text: str
    scale: str
    currency: str


@dataclass(frozen=True)
class Split:
    """A split or stock dividend of the Source's traded class: new shares per old share."""

    session: date
    factor: float


@dataclass(frozen=True)
class Quarter:
    value: float
    # xbrl, release or derived (a year less its first nine months).
    source: str
    # When the latest of its inputs was filed: the fact's, the release's or the later of the two.
    filed: date


@dataclass(frozen=True)
class Surprise:
    # computed, no_figure, ambiguous_figure, no_year_ago, short_history or no_dispersion.
    status: str
    period_end: date | None = None
    value: float | None = None
    year_ago: float | None = None
    year_ago_source: str | None = None
    changes: int = 0
    dispersion: float | None = None
    surprise: float | None = None
    concept: str | None = None


def restated(value: float, reported: date, day: date, splits: Sequence[Split]) -> float:
    """A per-share value reported on one day, in the shares of a later day."""
    factor = math.prod(split.factor for split in splits if reported < split.session <= day)
    return value / factor


class History:
    """The Source's quarterly values of one item, as known on a day, in one currency.

    `facts` are the Source's XBRL facts known then, `releases` the verified Reported figures of its
    earlier releases, `splits` its splits and stock dividends up to the day, and `current` the
    index of the quarter whose history it is.
    """

    def __init__(
        self,
        item: str,
        currency: str,
        facts: Iterable[Fact],
        releases: Iterable[ReleaseFigure],
        splits: Sequence[Split],
        day: date,
        current: int,
    ) -> None:
        self.item = item
        self.day = day
        self.splits = splits
        unit = f"{currency}/shares" if item == "eps_diluted_gaap" else currency
        order = EPS_CONCEPTS if item == "eps_diluted_gaap" else REVENUE_CONCEPTS
        self.facts = [fact for fact in facts if fact.concept in order and fact.unit == unit]
        # Each concept's latest fact of a quarter, a year (both by period end) and nine months (by
        # period start), the first of equally late ones, so that every lookup is one step.
        self._quarters: dict[tuple[str, int], Fact] = {}
        self._years: dict[tuple[str, int], Fact] = {}
        self._nine_months: dict[tuple[str, date], Fact] = {}
        for fact in self.facts:
            if _lasts(fact, "quarter"):
                _keep_latest(self._quarters, (fact.concept, quarter_index(fact.period_end)), fact)
            elif _lasts(fact, "full_year"):
                _keep_latest(self._years, (fact.concept, quarter_index(fact.period_end)), fact)
            elif _lasts(fact, "nine_months") and fact.period_start is not None:
                _keep_latest(self._nine_months, (fact.concept, fact.period_start), fact)
        self.releases = [
            figure
            for figure in releases
            if figure.item == item and figure.period == "quarter" and figure.currency == currency
        ]
        # The twelve quarters before the current one: its year-ago quarter and the eight changes.
        needed = [current - 3 * back for back in range(1, CHANGES + 5)]
        self.concepts: tuple[str, ...] = (
            order if item == "eps_diluted_gaap" else self._revenue_concepts(order, needed)
        )

    def _value(self, value: float, reported: date) -> float:
        if self.item != "eps_diluted_gaap":
            return value
        return restated(value, reported, self.day, self.splits)

    def _tagged(self, index: int, concepts: Sequence[str]) -> Fact | None:
        """The quarter's fact of the latest filing, of the first concept it reports."""
        found = [
            (fact, position)
            for position, concept in enumerate(concepts)
            if (fact := self._quarters.get((concept, index))) is not None
        ]
        if not found:
            return None
        return min(found, key=lambda pair: (-pair[0].filed.toordinal(), pair[1]))[0]

    def _revenue_concepts(self, order: Sequence[str], needed: Sequence[int]) -> tuple[str, ...]:
        """Revenue's concepts in the order they are read.

        First the concept that measured the Source's revenue in its latest earlier release that
        matches one, else the one with most of the history's quarters; then every other concept
        that agrees with it wherever both report a quarter, which bridges a change of concept.
        """
        quarters: dict[str, dict[int, float]] = {}
        for concept in order:
            for index in needed:
                fact = self._tagged(index, (concept,))
                if fact is not None:
                    quarters.setdefault(concept, {})[index] = fact.value
        if not quarters:
            return ()
        primary = self._matched_concept(order) or max(
            quarters, key=lambda concept: (len(quarters[concept]), -order.index(concept))
        )
        reported = quarters.get(primary, {})
        agreeing = [
            concept
            for concept in order
            if concept != primary and _agree(reported, quarters.get(concept, {}))
        ]
        return (primary, *agreeing)

    def _matched_concept(self, order: Sequence[str]) -> str | None:
        """The concept whose value matched the Source's latest earlier release that matches one."""
        for figure in sorted(self.releases, key=lambda figure: figure.accepted, reverse=True):
            index = quarter_index(figure.period_end)
            limit = tolerance(figure.value_text, figure.scale) + 1e-9
            for concept in order:
                fact = self._tagged(index, (concept,))
                if fact is not None and abs(fact.value - figure.value) <= limit:
                    return concept
        return None

    def quarter(self, index: int) -> Quarter | None:
        """A quarter's value: its XBRL fact, its release's figure, or its year less nine months."""
        tagged = self._tagged(index, self.concepts)
        if tagged is not None:
            return Quarter(self._value(tagged.value, tagged.filed), "xbrl", tagged.filed)
        released = [figure for figure in self.releases if quarter_index(figure.period_end) == index]
        if released:
            figure = max(released, key=lambda figure: figure.accepted)
            day = eastern_day(figure.accepted)
            return Quarter(self._value(figure.value, day), "release", day)
        return self._derived(index, self.concepts)

    def _derived(self, index: int, concepts: Sequence[str]) -> Quarter | None:
        for concept in concepts:
            year = self._years.get((concept, index))
            if year is None or year.period_start is None:
                continue
            nine = self._nine_months.get((concept, year.period_start))
            if nine is not None:
                value = self._value(year.value, year.filed) - self._value(nine.value, nine.filed)
                return Quarter(value, "derived", max(year.filed, nine.filed))
        return None


def _keep_latest[K](facts: dict[K, Fact], key: K, fact: Fact) -> None:
    """Keep the fact under its key unless one filed as late or later is there."""
    kept = facts.get(key)
    if kept is None or fact.filed > kept.filed:
        facts[key] = fact


def _agree(first: Mapping[int, float], second: Mapping[int, float]) -> bool:
    """Whether two concepts report the same revenue: equal to 0.1% in every quarter both report,
    of which there is at least one."""
    shared = first.keys() & second.keys()
    return bool(shared) and all(
        abs(first[index] - second[index]) <= AGREEMENT * max(abs(first[index]), abs(second[index]))
        for index in shared
    )


def _history_size(
    item: str, currency: str, facts: Iterable[Fact], earlier: Iterable[ReleaseFigure]
) -> int:
    """How many quarterly values of an item the Source's history has in a currency."""
    order = EPS_CONCEPTS if item == "eps_diluted_gaap" else REVENUE_CONCEPTS
    unit = f"{currency}/shares" if item == "eps_diluted_gaap" else currency
    tagged = sum(
        fact.concept in order and fact.unit == unit and _lasts(fact, "quarter") for fact in facts
    )
    released = sum(
        figure.item == item and figure.period == "quarter" and figure.currency == currency
        for figure in earlier
    )
    return tagged + released


def current_figure(
    figures: Sequence[ReleaseFigure],
    item: str,
    facts: Sequence[Fact] = (),
    earlier: Sequence[ReleaseFigure] = (),
) -> ReleaseFigure | str:
    """The disclosure's figure of its latest quarter, or why there is none to use.

    Several values in one currency are ambiguous; one in each of several currencies, such as per
    share and per ADS, leaves the currency of most of the history.
    """
    quarterly = [figure for figure in figures if figure.item == item and figure.period == "quarter"]
    if not quarterly:
        return "no_figure"
    latest = max(figure.period_end for figure in quarterly)
    by_currency: dict[str, list[ReleaseFigure]] = {}
    for figure in quarterly:
        if figure.period_end == latest:
            by_currency.setdefault(figure.currency, []).append(figure)
    if any(len({figure.value for figure in group}) > 1 for group in by_currency.values()):
        return "ambiguous_figure"
    currency = max(
        sorted(by_currency), key=lambda currency: _history_size(item, currency, facts, earlier)
    )
    return by_currency[currency][0]


def surprise(
    item: str,
    figures: Sequence[ReleaseFigure],
    facts: Sequence[Fact],
    earlier: Sequence[ReleaseFigure],
    splits: Sequence[Split],
    day: date,
) -> Surprise:
    """SUE or revenue surprise of a disclosure accepted on `day`, from what was known before it."""
    current = current_figure(figures, item, facts, earlier)
    if isinstance(current, str):
        return Surprise(current)
    index = quarter_index(current.period_end)
    history = History(item, current.currency, facts, earlier, splits, day, index)
    concept = history.concepts[0] if item == "revenue" and history.concepts else None
    known = {
        "status": "computed",
        "period_end": current.period_end,
        "value": current.value,
        "concept": concept,
    }
    year_ago = history.quarter(index - 12)
    if year_ago is None:
        return Surprise(**{**known, "status": "no_year_ago"})
    known |= {"year_ago": year_ago.value, "year_ago_source": year_ago.source}
    changes = []
    for back in range(1, CHANGES + 1):
        later, earlier_quarter = (
            history.quarter(index - 3 * back),
            history.quarter(index - 3 * back - 12),
        )
        if later is not None and earlier_quarter is not None:
            changes.append(later.value - earlier_quarter.value)
    known["changes"] = len(changes)
    if len(changes) < MIN_CHANGES:
        return Surprise(**{**known, "status": "short_history"})
    dispersion = statistics.stdev(changes)
    known["dispersion"] = dispersion
    if dispersion == 0:
        return Surprise(**{**known, "status": "no_dispersion"})
    return Surprise(**{**known, "surprise": (current.value - year_ago.value) / dispersion})


# Guidance

# The fiscal periods guidance can be matched on; the task's "other" covers the rest (a month, a
# multi-year target).
KEYED_PERIODS = (
    "quarter_1",
    "quarter_2",
    "quarter_3",
    "quarter_4",
    "half_1",
    "half_2",
    "full_year",
)
type GuidanceKey = tuple[str, str, str, str]


@dataclass(frozen=True)
class Guided:
    """One verified guidance item of one of the Source's disclosures."""

    accession: str
    accepted: datetime
    item: str
    label: str
    horizon_period: str
    fiscal_year: str
    status: str
    low: float | None
    high: float | None
    currency: str
    percent: bool

    @property
    def midpoint(self) -> float | None:
        if self.status != "given" or self.low is None or self.high is None:
            return None
        return (self.low + self.high) / 2


def guidance_key(guided: Guided) -> GuidanceKey | None:
    """What later guidance must share to update this one: the item (and the label of an item
    outside the list), the fiscal period and the fiscal year; None if they are unknown."""
    year = guided.fiscal_year.strip()
    if guided.horizon_period not in KEYED_PERIODS or not re.fullmatch(r"\d{4}", year):
        return None
    label = " ".join(guided.label.lower().split()) if guided.item == "other" else ""
    return (guided.item, label, guided.horizon_period, year)


def _state(guided: Guided) -> tuple[object, ...]:
    return (guided.status, guided.low, guided.high, guided.currency, guided.percent)


def disclosure_guidance(
    rows: Iterable[Guided],
) -> tuple[dict[GuidanceKey, Guided | None], list[Guided]]:
    """A disclosure's guidance by key, None where it states one key twice differently, and the
    items whose key is unknown."""
    keyed: dict[GuidanceKey, Guided | None] = {}
    unkeyed = []
    for guided in rows:
        key = guidance_key(guided)
        if key is None:
            unkeyed.append(guided)
        elif key not in keyed:
            keyed[key] = guided
        elif (seen := keyed[key]) is not None and _state(seen) != _state(guided):
            keyed[key] = None
    return keyed, unkeyed


@dataclass(frozen=True)
class GuidanceChange:
    guided: Guided
    # matched, initiated, withdrawn, ambiguous, unkeyed or incomparable.
    match: str
    prior: Guided | None = None
    change: float | None = None


def guidance_changes(own: Sequence[Guided], earlier: Sequence[Guided]) -> list[GuidanceChange]:
    """Each guidance item of a disclosure against the Source's latest earlier one with its key."""
    keyed, unkeyed = disclosure_guidance(own)
    by_disclosure: dict[str, list[Guided]] = {}
    for guided in earlier:
        by_disclosure.setdefault(guided.accession, []).append(guided)
    # Latest first: the first disclosure stating a key holds its prior guidance.
    history: list[Mapping[GuidanceKey, Guided | None]] = [
        disclosure_guidance(rows)[0]
        for rows in sorted(by_disclosure.values(), key=lambda rows: rows[0].accepted, reverse=True)
    ]
    results = [GuidanceChange(guided, "unkeyed") for guided in unkeyed]
    for key, guided in keyed.items():
        if guided is None:
            stated = [row for row in own if guidance_key(row) == key]
            results.extend(GuidanceChange(row, "ambiguous") for row in stated)
            continue
        stating = next((found for found in history if key in found), None)
        prior = None if stating is None else stating[key]
        results.append(_compare(guided, stating is not None, prior))
    return results


def _compare(guided: Guided, stated_before: bool, prior: Guided | None) -> GuidanceChange:
    """`prior` is the latest earlier guidance of the key; None with `stated_before` means that
    disclosure stated the key twice differently."""
    if guided.status == "withdrawn":
        return GuidanceChange(guided, "withdrawn", prior)
    if stated_before and prior is None:
        return GuidanceChange(guided, "incomparable")
    if prior is None or prior.status == "withdrawn":
        return GuidanceChange(guided, "initiated", prior)
    new, old = guided.midpoint, prior.midpoint
    comparable = (guided.currency, guided.percent) == (prior.currency, prior.percent)
    if new is None or old is None or old == 0 or not comparable:
        return GuidanceChange(guided, "incomparable", prior)
    return GuidanceChange(guided, "matched", prior, (new - old) / abs(old))
