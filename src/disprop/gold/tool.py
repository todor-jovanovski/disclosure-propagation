"""The labeling tool: a local web app over the Gold set's items (`disprop gold label`).

It serves one component's items at a time, in order: the development split first, since the
Research model comparison runs on it, a report's passages together, and the Shock card reserve
stratum by stratum until each has its quota of Events. An item shows its text, the pre-fill as a
proposal unless it is blind, and each field's rule from the annotation guide; a saved label must
quote the text verbatim and name counterparties as written, and is appended to its component's
file with the seconds it took and what pre-fill was shown. Once a candidate has run, the review
queue returns to labeled passages where it found records that match no label, which the author
adds to the label or rejects, so recall is measured against the pooled relationships.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.resources import files
from typing import Any

import polars as pl
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ValidationError

from disprop.extraction import names_in, verified
from disprop.gold import prefill
from disprop.gold.content import (
    Content,
    earlier_disclosures,
    filing_content,
    filing_row,
    passage_content,
)
from disprop.gold.draw import ANNUAL_REPORTS, SHOCK_CARDS
from disprop.gold.evaluation import same_name
from disprop.gold.forms import form
from disprop.gold.guide import Guide, read_guide
from disprop.gold.keys import with_passage_keys
from disprop.gold.labels import LABELS, LabelRecord
from disprop.gold.sampling import DEVELOPMENT
from disprop.gold.store import GoldStore
from disprop.pipeline import Context

TITLES = {
    "annual_reports": "Annual report passages",
    "six_k": "6-K classification",
    "officer_change": "CEO and CFO changes",
    "shock_cards": "Shock cards",
    "link_audit": "Link audit",
    "statement_audit": "Statement audit",
}
STATIC = files("disprop.gold").joinpath("static")
MEDIA_TYPES = {".js": "text/javascript", ".css": "text/css"}


RECORD_FIELDS = (
    "counterparty",
    "role",
    "quote",
    "flow",
    "revenue_share",
    "supplier_dependency",
    "customer_dependency",
    "specificity",
    "prominence",
)


def _partition(context: Context, dataset: str, accession: str) -> pl.DataFrame | None:
    if not context.tables.exists(dataset, accession):
        return None
    return context.tables.read(dataset, [accession])


class QuoteError(ValueError):
    """A label quotes text or names a counterparty that the item does not hold."""


@dataclass
class Workbench:
    context: Context
    store: GoldStore
    guide: Guide

    def items(self, component: str) -> pl.DataFrame:
        """A component's items in labeling order."""
        items = self.store.items().filter(pl.col("component") == component)
        first = (pl.col("split") != DEVELOPMENT).alias("_later")
        if component == ANNUAL_REPORTS:
            order = ["accession", "passage"]
        elif component == SHOCK_CARDS:
            order = ["item_stratum", "reserve"]
        else:
            order = ["accession"]
        return items.with_columns(first).sort("_later", *order).drop("_later")

    def item(self, component: str, item: str) -> dict[str, Any]:
        rows = self.items(component).filter(pl.col("item") == item)
        if rows.is_empty():
            raise KeyError(f"{component} has no item {item}")
        return rows.row(0, named=True)

    def quotas(self) -> dict[tuple[str, str], int]:
        units = self.store.units().filter(pl.col("component") == SHOCK_CARDS)
        quotas = units.group_by("split", "stratum").agg(pl.col("quota").first())
        return {(split, stratum): quota for split, stratum, quota in quotas.iter_rows()}

    def events_needed(self) -> dict[tuple[str, str], int]:
        """Each Shock card stratum's Events still wanted: its quota less those labeled."""
        labels = self.store.labels(SHOCK_CARDS)
        needed = dict(self.quotas())
        for row in self.items(SHOCK_CARDS).iter_rows(named=True):
            label = labels.get(row["item"])
            key = (row["split"], row["item_stratum"])
            if label is not None and label.label.get("is_event") and key in needed:
                needed[key] = max(0, needed[key] - 1)
        return needed

    def queue(self, component: str) -> list[str]:
        """The items still to label, in order; a Shock card stratum ends at its quota."""
        labels = self.store.labels(component)
        rows = self.items(component).iter_rows(named=True)
        if component != SHOCK_CARDS:
            return [row["item"] for row in rows if row["item"] not in labels]
        needed = self.events_needed()
        return [
            row["item"]
            for row in rows
            if row["item"] not in labels and needed.get((row["split"], row["item_stratum"]), 0)
        ]

    def progress(self, component: str) -> dict[str, Any]:
        items = self.items(component)
        labels = self.store.labels(component)
        labeled = items.filter(pl.col("item").is_in(list(labels)))
        return {
            "component": component,
            "title": TITLES[component],
            "items": items.height,
            "blind": int(items.get_column("blind").sum()),
            "labeled": labeled.height,
            # Shock cards count the Events still wanted, as the reserve holds more disclosures.
            "remaining": (
                sum(self.events_needed().values())
                if component == SHOCK_CARDS
                else len(self.queue(component))
            ),
            "seconds": sum(record.seconds for record in labels.values()),
        }

    def candidates(self, row: dict[str, Any], label: dict[str, Any] | None) -> list[dict]:
        """A passage's verified Link records from the candidate that last ran on its report,
        less those its label holds or rejected: what the recall pool still asks about."""
        records = _partition(self.context, "link_records", row["accession"])
        if records is None or label is None:
            return []
        passages = with_passage_keys(
            self.context.tables.read("annual_report_passages", [row["accession"]])
        )
        keyed = passages.filter(pl.col("passage_key") == row["item"].split(":", 1)[1])
        if keyed.is_empty():
            return []
        number = keyed.item(0, "passage")
        found = records.filter(
            pl.col("passage") == number, pl.col("quote_verified"), pl.col("name_found")
        ).to_dicts()
        known = [*label["relationships"], *label.get("rejected", [])]
        return [
            {key: record[key] for key in RECORD_FIELDS}
            for record in found
            if not any(
                record["role"] == other["role"]
                and same_name(record["counterparty"], other["counterparty"])
                for other in known
            )
        ]

    def review_queue(self) -> list[str]:
        """Labeled passages with candidate records still unreviewed, in labeling order."""
        labels = self.store.labels(ANNUAL_REPORTS)
        reports = {
            accession
            for accession in self.items(ANNUAL_REPORTS).get_column("accession").unique()
            if self.context.tables.exists("link_records", accession)
        }
        return [
            row["item"]
            for row in self.items(ANNUAL_REPORTS).iter_rows(named=True)
            if row["accession"] in reports
            and row["item"] in labels
            and self.candidates(row, labels[row["item"]].label)
        ]

    def content(self, component: str, row: dict[str, Any]) -> Content:
        if component == ANNUAL_REPORTS:
            passage_key = row["item"].split(":", 1)[1]
            return passage_content(self.context, row["accession"], passage_key)
        return filing_content(self.context, filing_row(self.context, row["accession"]))

    def payload(self, component: str, item: str) -> dict[str, Any]:
        row = self.item(component, item)
        content = self.content(component, row)
        saved = self.store.labels(component).get(item)
        proposal = None if row["blind"] else prefill.proposal(self.context, component, row)
        payload: dict[str, Any] = {
            "component": component,
            "item": item,
            "split": row["split"],
            "blind": row["blind"],
            "content": content.as_json(),
            "label": saved.label if saved else None,
            "labeled_at": saved.labeled_at.isoformat() if saved else None,
            "proposal": proposal.label if proposal else None,
            "prefill": proposal.shown.model_dump() if proposal else None,
        }
        if component == ANNUAL_REPORTS:
            payload["candidates"] = self.candidates(row, saved.label if saved else None)
        if component == SHOCK_CARDS:
            payload["earlier"] = earlier_disclosures(
                self.context, filing_row(self.context, row["accession"])
            )
        return payload

    def save(self, component: str, item: str, label: dict[str, Any], seconds: int) -> LabelRecord:
        row = self.item(component, item)
        validated = LABELS[component].model_validate(label)
        text = self.content(component, row).text()
        problems = [
            f"{what} {value!r} is not in the text"
            for what, value in _quoted(validated.model_dump())
            if not (verified(value, text) if what == "quote" else names_in(value, text))
        ]
        if problems:
            raise QuoteError("; ".join(problems))
        shown = None if row["blind"] else prefill.proposal(self.context, component, row)
        record = LabelRecord(
            item=item,
            labeled_at=datetime.now(UTC),
            seconds=max(0, seconds),
            blind=row["blind"],
            prefill=shown.shown if shown else None,
            guide=self.guide.digest,
            label=validated.model_dump(mode="json"),
        )
        self.store.append_label(component, record)
        return record


def _quoted(value: object) -> Iterator[tuple[str, str]]:
    """Every non-empty quote and counterparty name in a label."""
    if isinstance(value, dict):
        for key, nested in value.items():
            if key in ("quote", "counterparty") and isinstance(nested, str) and nested.strip():
                yield key, nested
            else:
                yield from _quoted(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from _quoted(nested)


class Save(BaseModel):
    label: dict[str, Any]
    seconds: int = 0


def create_app(workbench: Workbench) -> FastAPI:
    app = FastAPI(title="Gold set labeling", docs_url=None, redoc_url=None)

    def component_of(component: str) -> str:
        if component not in LABELS:
            raise HTTPException(404, f"no component {component}")
        return component

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return STATIC.joinpath("index.html").read_text()

    @app.get("/static/{name}")
    def static(name: str) -> Response:
        resource = STATIC.joinpath(name)
        suffix = name[name.rfind(".") :]
        if suffix not in MEDIA_TYPES or not resource.is_file():
            raise HTTPException(404)
        return Response(resource.read_text(), media_type=MEDIA_TYPES[suffix])

    @app.get("/api/components")
    def components() -> dict[str, Any]:
        workbench.guide = read_guide()
        return {
            "general": workbench.guide.general,
            "guide": workbench.guide.digest,
            "components": [
                workbench.progress(name) for name in LABELS if not workbench.items(name).is_empty()
            ],
        }

    @app.get("/api/components/{component}/form")
    def component_form(component: str) -> dict[str, Any]:
        return form(component_of(component), workbench.guide)

    @app.get("/api/components/{component}/items")
    def component_items(component: str) -> list[dict[str, Any]]:
        labels = workbench.store.labels(component_of(component))
        return [
            {
                "item": row["item"],
                "split": row["split"],
                "blind": row["blind"],
                "labeled": row["item"] in labels,
            }
            for row in workbench.items(component).iter_rows(named=True)
        ]

    @app.get("/api/components/{component}/next")
    def next_item(component: str) -> dict[str, Any]:
        queue = workbench.queue(component_of(component))
        return {"item": queue[0] if queue else None, "remaining": len(queue)}

    @app.get("/api/review/next")
    def next_review() -> dict[str, Any]:
        queue = workbench.review_queue()
        return {"item": queue[0] if queue else None, "remaining": len(queue)}

    @app.get("/api/items/{component}/{item}")
    def get_item(component: str, item: str) -> dict[str, Any]:
        try:
            return workbench.payload(component_of(component), item)
        except KeyError as error:
            raise HTTPException(404, str(error)) from error

    @app.put("/api/items/{component}/{item}")
    def put_item(component: str, item: str, body: Save) -> dict[str, Any]:
        try:
            workbench.save(component_of(component), item, body.label, body.seconds)
        except ValidationError as error:
            details = [
                f"{'.'.join(str(part) for part in problem['loc']) or 'label'}: {problem['msg']}"
                for problem in error.errors()
            ]
            raise HTTPException(422, details) from error
        except QuoteError as error:
            raise HTTPException(422, [str(error)]) from error
        queue = workbench.queue(component)
        return {"next": queue[0] if queue else None, "remaining": len(queue)}

    @app.get("/api/filings/{accession}")
    def filing(accession: str) -> dict[str, Any]:
        try:
            row = filing_row(workbench.context, accession)
        except KeyError as error:
            raise HTTPException(404, str(error)) from error
        return filing_content(workbench.context, row).as_json()

    return app
