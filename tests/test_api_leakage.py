"""Leakage tests for the API: at any moment, every answer equals the answer from a store that holds
only what was known at that moment.

The truncated store is cut by each table's Knowledge time, written here independently of the API's
own filters: prices at a session's close, filings at acceptance, names when known (with ends still
to come read as open), and correlation partners at the close of the session they were measured on.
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
from disprop.tables import Tables
from tests import serving_store
from tests.serving_store import ALPHA_EXIT_COSTS, BETA_EXIT_COSTS, at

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
    at(date(2022, 10, 27), 21, 5),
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
    }
    copy = Tables(root)
    for dataset, frame in frames.items():
        copy.write(dataset, "all", frame, fingerprint="test")
    return copy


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
        "/v1/events/0000000001-06",
        "/v1/updates?since=2021-01-01T00:00:00Z",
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
    tables = serving_store.build(root / "tables")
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
    assert len(merged["/v1/events/0000000001-06"][1]["event"]["disclosures"]) == 2
    assert all(status == 200 for status, _ in answers(full, MOMENTS[-1]).values())
