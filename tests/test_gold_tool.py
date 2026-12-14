import json
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient

from disprop.config import Settings
from disprop.gold.guide import read_guide
from disprop.gold.keys import with_passage_keys
from disprop.gold.labels import LabelRecord
from disprop.gold.store import ITEM_COLUMNS, UNIT_COLUMNS, GoldStore
from disprop.gold.tool import Workbench, create_app
from disprop.pipeline import Context
from disprop.raw import RawStore
from disprop.steps.annual_reports import DOCUMENTS_SCHEMA as REPORT_DOCUMENTS
from disprop.steps.annual_reports import PASSAGES_SCHEMA
from disprop.steps.disclosures import DOCUMENTS_SCHEMA as DISCLOSURE_DOCUMENTS
from disprop.steps.links import LINK_RECORDS_SCHEMA
from disprop.tables import Tables

ACCEPTED = datetime(2022, 3, 1, 21, 0, tzinfo=UTC)
INDEX = """<div class="companyInfo"><span class="companyName">ACME CORP (Filer)
<acronym title="Central Index Key">CIK</acronym>:
<a href="/cgi-bin/browse-edgar?CIK=0000000001&amp;action=getcompany">0000000001</a></span></div>"""
PASSAGES = [
    "We sell our sensors to automakers around the world.",
    "Our largest customer, Ford Motor Company, accounted for 23% of net sales in 2021.",
    "Competition is intense in all of our markets.",
]


def _document(raw: RawStore, accession: str, name: str, content: str) -> dict:
    stored = raw.put_bytes(
        source="sec", key=f"{accession}/{name}", url=name, content=content.encode()
    )
    return {"document": name, "size": stored.size, "sha256": stored.sha256}


@pytest.fixture
def workbench(tmp_path: Path) -> Workbench:
    settings = Settings(data_dir=tmp_path / "data", gold_dir=tmp_path / "gold", corpus="gold")
    tables = Tables(settings.tables_dir)
    raw = RawStore(settings.raw_dir)
    report, six_k = "0000000001-22-000001", "0000000001-22-000002"
    passages = pl.DataFrame(
        [
            {
                "cik": 1,
                "accession": report,
                "form": "10-K",
                "accepted_at": ACCEPTED,
                "passage": number,
                "section": "1",
                "heading": "Customers",
                "first_block": number,
                "last_block": number,
                "table": False,
                "text": text,
                "names": [],
                "relationship": [],
                "concentration": [],
                "selected": True,
            }
            for number, text in enumerate(PASSAGES)
        ],
        schema=PASSAGES_SCHEMA,
    )
    tables.write("annual_report_passages", report, passages, "f")
    common = {"cik": 1, "form": "10-K", "accepted_at": ACCEPTED, "sequence": 0}
    index = {**common, "accession": report, "type": "INDEX", "description": "", "role": "index"}
    tables.write(
        "annual_report_documents",
        report,
        pl.DataFrame(
            [{**index, **_document(raw, report, "index.htm", INDEX)}], schema=REPORT_DOCUMENTS
        ),
        "f",
    )
    release = "<p>ACME Reports Fourth Quarter Revenue of $12.3 Million, Up 8%</p>"
    disclosure = {"cik": 1, "accession": six_k, "form": "6-K", "accepted_at": ACCEPTED}
    tables.write(
        "disclosure_documents",
        six_k,
        pl.DataFrame(
            [
                {
                    **disclosure,
                    "sequence": 0,
                    "type": "INDEX",
                    "description": "",
                    **_document(raw, six_k, "i.htm", INDEX),
                },
                {
                    **disclosure,
                    "sequence": 1,
                    "type": "EX-99.1",
                    "description": "Press release",
                    **_document(raw, six_k, "ex.htm", release),
                },
            ],
            schema=DISCLOSURE_DOCUMENTS,
        ),
        "f",
    )
    tables.write(
        "filings",
        "all",
        pl.DataFrame(
            [{**disclosure, "items": None, "primary_doc_description": None}],
            schema={
                **{k: v for k, v in DISCLOSURE_DOCUMENTS.items() if k in disclosure},
                "items": pl.List(pl.String()),
                "primary_doc_description": pl.String(),
            },
        ),
        "f",
    )
    store = GoldStore(settings.gold_dir)
    keys = with_passage_keys(passages)["passage_key"].to_list()
    store.write_units(pl.DataFrame(schema=UNIT_COLUMNS), {})
    items = pl.DataFrame(
        [
            *(
                {
                    "component": "annual_reports",
                    "item": f"{report}:{key}",
                    "accession": report,
                    "cik": 1,
                    "split": "test",
                    "blind": number == 0,
                    "passage": number,
                    "passage_key": key,
                }
                for number, key in enumerate(keys)
            ),
            {
                "component": "six_k",
                "item": six_k,
                "accession": six_k,
                "cik": 1,
                "split": "development",
                "blind": True,
            },
        ]
    )
    store.write_items(
        items.with_columns(
            pl.lit(None, pl.String).alias(name)
            for name in ITEM_COLUMNS
            if name not in items.columns
        ),
        {},
    )
    context = Context(settings=settings, tables=tables, raw=raw)
    return Workbench(context, store, read_guide())


def test_the_tool_serves_items_in_order_with_their_text(workbench: Workbench) -> None:
    client = TestClient(create_app(workbench))
    components = client.get("/api/components").json()["components"]
    assert [(c["component"], c["items"], c["blind"]) for c in components] == [
        ("annual_reports", 3, 1),
        ("six_k", 1, 1),
    ]
    first = client.get("/api/components/annual_reports/next").json()["item"]
    payload = client.get(f"/api/items/annual_reports/{first}").json()
    assert payload["blind"] is True
    assert payload["proposal"] is None
    assert payload["content"]["heading"] == "ACME CORP: 10-K accepted 2022-03-01"
    focus = [panel for panel in payload["content"]["panels"] if panel["focus"]]
    assert [block["text"] for block in focus[0]["blocks"]] == [PASSAGES[0]]
    six_k = client.get("/api/items/six_k/0000000001-22-000002").json()
    assert six_k["content"]["panels"][0]["title"] == "Press release"


def test_labels_must_quote_the_text_and_are_appended(workbench: Workbench) -> None:
    client = TestClient(create_app(workbench))
    items = client.get("/api/components/annual_reports/items").json()
    second = items[1]["item"]
    relationship = {
        "counterparty": "Ford Motor Company",
        "role": "customer",
        "quote": "Our largest customer, Ford Motor Company, accounted for 23% of net sales",
        "flow": "goods",
        "revenue_share": 23,
        "supplier_dependency": "largest_customer",
        "customer_dependency": "mentioned",
        "specificity": "unknown",
        "prominence": "not_applicable",
    }
    misquoted = {**relationship, "quote": "Ford accounted for a quarter of our sales"}
    rejected = client.put(
        f"/api/items/annual_reports/{second}",
        json={"label": {"relationships": [misquoted]}, "seconds": 40},
    )
    assert rejected.status_code == 422
    assert "is not in the text" in rejected.json()["detail"][0]
    competitor = {**relationship, "role": "competitor"}
    inconsistent = client.put(
        f"/api/items/annual_reports/{second}", json={"label": {"relationships": [competitor]}}
    )
    assert inconsistent.status_code == 422

    saved = client.put(
        f"/api/items/annual_reports/{second}",
        json={"label": {"relationships": [relationship]}, "seconds": 40},
    )
    assert saved.status_code == 200
    assert saved.json()["remaining"] == 2
    lines = (workbench.store.root / "labels" / "annual_reports.jsonl").read_text().splitlines()
    record = json.loads(lines[0])
    assert record["item"] == second
    assert record["seconds"] == 40
    assert record["blind"] is False
    assert record["guide"] == workbench.guide.digest
    assert record["label"]["relationships"][0]["revenue_share"] == 23
    assert second not in workbench.queue("annual_reports")


def test_a_candidates_unmatched_records_return_for_review(workbench: Workbench) -> None:
    client = TestClient(create_app(workbench))
    report = "0000000001-22-000001"
    record = {
        "cik": 1,
        "accession": report,
        "accepted_at": ACCEPTED,
        "passage": 1,
        "counterparty": "Ford Motor Company",
        "role": "customer",
        "flow": "goods",
        "revenue_share": 23.0,
        "supplier_dependency": "largest_customer",
        "customer_dependency": "mentioned",
        "specificity": "unknown",
        "prominence": "not_applicable",
        "quote": "Our largest customer, Ford Motor Company, accounted for 23% of net sales",
        "quote_verified": True,
        "name_found": True,
    }
    workbench.context.tables.write(
        "link_records", report, pl.DataFrame([record], schema=LINK_RECORDS_SCHEMA), "f"
    )
    second = client.get("/api/components/annual_reports/items").json()[1]["item"]
    assert client.get("/api/review/next").json()["item"] is None
    client.put(f"/api/items/annual_reports/{second}", json={"label": {}})
    assert client.get("/api/review/next").json()["item"] == second
    payload = client.get(f"/api/items/annual_reports/{second}").json()
    assert [c["counterparty"] for c in payload["candidates"]] == ["Ford Motor Company"]

    rejected = {"rejected": [{"counterparty": "Ford Motor Company", "role": "customer"}]}
    client.put(f"/api/items/annual_reports/{second}", json={"label": rejected})
    assert client.get("/api/review/next").json()["item"] is None


def test_a_shock_card_stratum_is_labeled_until_its_quota_of_events(tmp_path: Path) -> None:
    store = GoldStore(tmp_path / "gold")
    units = pl.DataFrame(
        {
            "component": ["shock_cards"] * 4,
            "accession": ["a", "b", "c", "d"],
            "split": ["test"] * 4,
            "stratum": ["six_k/holdout"] * 4,
            "quota": [1] * 4,
            "reserve": [1, 2, 3, 4],
        }
    )
    store.write_units(
        units.with_columns(
            pl.lit(None).cast(dtype).alias(name)
            for name, dtype in UNIT_COLUMNS.items()
            if name not in units.columns
        ),
        {},
    )
    items = units.rename({"stratum": "item_stratum"}).with_columns(
        pl.col("accession").alias("item"), pl.lit(False).alias("blind")
    )
    store.write_items(
        items.with_columns(
            pl.lit(None).cast(dtype).alias(name)
            for name, dtype in ITEM_COLUMNS.items()
            if name not in items.columns
        ),
        {},
    )
    context = Context(settings=Settings(), tables=Tables(tmp_path), raw=RawStore(tmp_path / "raw"))
    workbench = Workbench(context, store, read_guide())
    assert workbench.queue("shock_cards") == ["a", "b", "c", "d"]

    def label(item: str, is_event: bool) -> None:
        kind = "update" if is_event else "not_applicable"
        record = {"is_event": is_event, "release_kind": kind, "entries": []}
        store.append_label(
            "shock_cards",
            LabelRecord(
                item=item,
                labeled_at=ACCEPTED,
                seconds=1,
                blind=False,
                prefill=None,
                guide="g",
                label=record,
            ),
        )

    label("a", is_event=False)
    assert workbench.queue("shock_cards") == ["b", "c", "d"]
    label("b", is_event=True)
    assert workbench.queue("shock_cards") == []
    assert workbench.progress("shock_cards")["remaining"] == 0
