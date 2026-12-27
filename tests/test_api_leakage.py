"""Leakage tests for the API: at any moment, every answer equals the answer from a store that holds
only what was known at that moment.

The truncated store is cut by each table's Knowledge time, written here independently of the API's
own filters: prices at a session's close, filings at acceptance, names when known (with ends still
to come read as open), and correlation partners at the close of the session they were measured on.
The model steps' tables are cut by the acceptance of what each partition read, an annual report or a
disclosure, and a Novelty judged with a disclosure accepted later is not known yet.
"""

from datetime import date, datetime
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient

from disprop.api.app import create_app
from disprop.api.models import Holdings, Position
from disprop.api.publish import publish
from disprop.api.state import HoldingsStore
from disprop.delistings import delistings
from disprop.tables import Tables
from tests import serving_store
from tests.serving_store import (
    ALPHA_EXIT_COSTS,
    ALPHA_JULY_RELEASE,
    BETA_EXIT_COSTS,
    GAMMA_SIX_K,
    at,
)

TOKEN = "test-token"
HOLDINGS = Holdings(
    holdings=[Position(cik=1, shares=100), Position(cik=2, shares=50)], watchlist=[3]
)
MOMENTS = [
    at(date(2021, 3, 15), 15),
    at(date(2022, 1, 10), 12),
    at(date(2022, 3, 15), 21),
    at(date(2022, 6, 1), 0),
    at(date(2022, 7, 28), 11),
    at(date(2022, 7, 28), 12),
    at(date(2022, 9, 15), 12),
    at(date(2022, 10, 7), 12),
    at(date(2022, 10, 11), 12),
    at(date(2022, 10, 21), 12),
    at(date(2022, 10, 27), 21, 5),
    at(date(2022, 11, 15), 12),
    at(date(2022, 11, 15), 15),
]


def known_at(tables: Tables, moment: datetime, root: Path) -> Tables:
    """A copy of the store with only the rows known at the moment."""
    sessions = tables.read("sessions")
    closed = sessions.filter(pl.col("close_at") <= moment).get_column("session")
    aliases = tables.read("aliases").filter(pl.col("known_at") <= moment)
    frames = {
        "sessions": sessions,
        "universe": tables.read("universe").filter(pl.col("session").is_in(closed.implode())),
        "baseline_ranges": tables.read("baseline_ranges").filter(
            pl.col("session").is_in(closed.implode())
        ),
        "event_filings": tables.read("event_filings").filter(pl.col("accepted_at") <= moment),
        "aliases": aliases.with_columns(
            pl.when(pl.col("valid_to") <= moment).then(pl.col("valid_to")).alias("valid_to")
        ),
        "sic_descriptions": tables.read("sic_descriptions"),
        "correlation_partners": tables.read("correlation_partners").filter(
            pl.col("as_of").is_in(closed.implode())
        ),
        "disclosure_screens": tables.read("disclosure_screens").filter(
            pl.col("accepted_at") <= moment
        ),
        "delistings": delistings(
            serving_store.delisting_filings().filter(pl.col("accepted_at") <= moment),
            tables.read("universe").filter(pl.col("session").is_in(closed.implode())),
            sessions,
        ),
        "annual_reports": tables.read("annual_reports").filter(pl.col("accepted_at") <= moment),
        "link_evidence": tables.read("link_evidence").filter(pl.col("accepted_at") <= moment),
        "shock_cards": _cards_known_at(tables.read("shock_cards"), moment),
        "headlines": tables.read("headlines").filter(pl.col("created_at") <= moment),
        "company_headlines": tables.read("company_headlines").filter(
            pl.col("created_at") <= moment
        ),
        "earnings_dates": tables.read("earnings_dates").filter(pl.col("known_at") <= moment),
        "option_moves": tables.read("option_moves").filter(pl.col("known_at") <= moment),
        "baseline_coverage": tables.read("baseline_coverage").filter(
            pl.col("resolved").is_in(closed.implode())
        ),
        "impact_forecasts": tables.read("impact_forecasts")
        .filter(pl.col("known_at") <= moment)
        .with_columns(pl.when(pl.col("resolved_at") <= moment).then(pl.col("realized"))),
    }
    copy = Tables(root)
    for dataset, frame in frames.items():
        partition = "development" if dataset == "shock_cards" else "all"
        copy.write(dataset, partition, frame, fingerprint="test")
    accepted = dict(
        pl.concat(
            [
                tables.read(dataset).select("accession", "accepted_at")
                for dataset in ("event_filings", "disclosure_screens", "annual_reports")
            ]
        ).iter_rows()
    )
    for dataset in (
        "resolved_link_records",
        "unnamed_dependencies",
        "disclosure_classes",
        "shock_statements",
        "unmasked_quotes",
        "release_kinds",
        "reported_figures",
        "guidance",
    ):
        for partition in tables.partitions(dataset):
            if accepted[partition] <= moment:
                copy.write(dataset, partition, tables.read(dataset, [partition]), "test")
    return copy


def _cards_known_at(cards: pl.DataFrame, moment: datetime) -> pl.DataFrame:
    """The statements known at the moment, with Novelty only where every statement of the Event
    it was judged with is."""
    complete = cards.group_by("event_id").agg((pl.col("accepted_at").max() <= moment).alias("done"))
    return (
        cards.filter(pl.col("accepted_at") <= moment)
        .join(complete, on="event_id")
        .with_columns(pl.when("done").then(pl.col("novelty")).alias("novelty"))
        .drop("done")
    )


def client_for(tables: Tables, root: Path) -> TestClient:
    serving, state = root / "serving.duckdb", root / "state.sqlite"
    publish(tables, serving)
    HoldingsStore(state).replace(HOLDINGS)
    app = create_app(token=TOKEN, serving=serving, state=state)
    return TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})


def answers(client: TestClient, moment: datetime) -> dict[str, Any]:
    """Every as-of answer the API gives at the moment."""
    paths = [
        "/v1/portfolio",
        "/v1/portfolio/history",
        "/v1/calendar",
        "/v1/events",
        "/v1/companies/1",
        "/v1/companies/2",
        "/v1/companies/3",
        "/v1/companies/1/prices",
        "/v1/companies/3/prices",
        "/v1/companies?query=a",
        "/v1/companies?query=b",
        f"/v1/events/{BETA_EXIT_COSTS}",
        f"/v1/events/{ALPHA_EXIT_COSTS}",
        f"/v1/events/{ALPHA_JULY_RELEASE}",
        f"/v1/events/{GAMMA_SIX_K}",
        "/v1/updates?since=2021-01-01T00:00:00Z",
        "/v1/exposure",
        "/v1/track-record",
    ]
    result = {}
    for path in paths:
        separator = "&" if "?" in path else "?"
        response = client.get(f"{path}{separator}as_of={moment.isoformat()}".replace("+", "%2B"))
        result[path] = (response.status_code, response.json())
    return result


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> tuple[Tables, TestClient]:
    root = tmp_path_factory.mktemp("full")
    tables = serving_store.build(root / "tables", forecasts=True)
    return tables, client_for(tables, root)


@pytest.mark.parametrize("moment", MOMENTS, ids=lambda moment: moment.isoformat())
def test_answers_use_only_what_was_known_at_the_moment(
    store: tuple[Tables, TestClient], moment: datetime, tmp_path: Path
) -> None:
    tables, full = store
    truncated = client_for(known_at(tables, moment, tmp_path / "tables"), tmp_path)

    expected, actual = answers(truncated, moment), answers(full, moment)

    for path, answer in expected.items():
        assert actual[path] == answer, path


def test_the_moments_exercise_what_they_should(store: tuple[Tables, TestClient]) -> None:
    """Guards the test above against passing vacuously."""
    _, full = store
    early, merged = answers(full, MOMENTS[0]), answers(full, at(date(2022, 7, 28), 12))

    assert early["/v1/companies/3"][0] == 404
    assert merged[f"/v1/events/{ALPHA_EXIT_COSTS}"][0] == 200
    release = merged[f"/v1/events/{ALPHA_JULY_RELEASE}"][1]
    assert len(release["event"]["disclosures"]) == 2
    assert [statement["novelty"] for statement in release["shock_card"]["statements"]] == [
        "changed",
        "new",
    ]
    before_exit_costs = answers(full, at(date(2022, 7, 28), 11))
    card = before_exit_costs[f"/v1/events/{ALPHA_JULY_RELEASE}"][1]["shock_card"]
    assert [statement["novelty"] for statement in card["statements"]] == [None]
    # The headline of the morning after the release is in its Event's window once published.
    assert before_exit_costs[f"/v1/events/{ALPHA_JULY_RELEASE}"][1]["headlines"] == []
    window = merged[f"/v1/events/{ALPHA_JULY_RELEASE}"][1]["headlines"]
    assert [headline["headline"] for headline in window] == [
        "Alpha Corp shares rise after its results"
    ]
    company = answers(full, MOMENTS[-1])["/v1/companies/1"][1]["headlines"]
    assert [headline["headline"] for headline in company] == [
        "Alpha Corp shares rise after its results",
        "Alpha Corp names a new supplier",
    ]

    def competitors(moment: datetime) -> list[str]:
        links = answers(full, moment)["/v1/companies/1"][1]["network"]["links"]
        return [link["name"] for link in links if link["role"] == "competitor"]

    # Gamma's last trade and delisting notice came on 3 October, and five sessions tell.
    assert competitors(at(date(2022, 10, 7), 12)) == ["Gamma Holdings"]
    assert competitors(at(date(2022, 10, 11), 12)) == []
    assert all(status == 200 for status, _ in answers(full, MOMENTS[-1]).values())
