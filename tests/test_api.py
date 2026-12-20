import math
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from disprop.api.app import create_app, openapi_document
from disprop.api.cli import pairing_link
from disprop.api.models import Device
from disprop.api.publish import publish
from disprop.api.state import DeviceStore, LiveState
from tests import serving_store
from tests.serving_store import ALPHA_EXIT_COSTS, BETA_EXIT_COSTS, SIGMA, at

TOKEN = "test-token"
SHARED = Path(__file__).parents[1] / "packages" / "shared"


@pytest.fixture(scope="module")
def serving(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("store")
    target = root / "serving" / "disprop.duckdb"
    publish(serving_store.build(root / "tables"), target)
    return target


@pytest.fixture
def client(serving: Path, tmp_path: Path) -> TestClient:
    app = create_app(token=TOKEN, serving=serving, state=tmp_path / "state.sqlite")
    return TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})


def get(client: TestClient, path: str, moment: datetime | None = None, **query: Any) -> Any:
    if moment is not None:
        query["as_of"] = moment.isoformat()
    response = client.get(path, params=query)
    assert response.status_code == 200, response.text
    return response.json()


def hold(client: TestClient, holdings: dict[int, float], watchlist: list[int]) -> None:
    body = {
        "holdings": [{"cik": cik, "shares": shares} for cik, shares in holdings.items()],
        "watchlist": watchlist,
    }
    response = client.put("/v1/holdings", json=body)
    assert response.status_code == 200, response.text


def test_requests_need_the_device_token(client: TestClient) -> None:
    assert client.get("/v1/status").status_code == 200
    assert client.get("/v1/status", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/v1/status", headers={"Authorization": ""}).status_code == 401


def test_the_api_needs_a_token_to_start(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="DISPROP_API_TOKEN"):
        create_app(token="", serving=tmp_path, state=tmp_path)


def test_without_a_published_database_the_api_is_unavailable(tmp_path: Path) -> None:
    app = create_app(token=TOKEN, serving=tmp_path / "missing.duckdb", state=tmp_path / "s")
    client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})

    response = client.get("/v1/status")

    assert response.status_code == 503
    assert "disprop api publish" in response.json()["detail"]


def test_the_committed_schema_is_current() -> None:
    committed = (SHARED / "openapi.json").read_text()
    assert committed == openapi_document(), "the API changed: run `pnpm generate`"


def test_status_describes_the_published_data(client: TestClient) -> None:
    status = get(client, "/v1/status")

    assert status["prices_through"] == serving_store.LAST.isoformat()
    assert status["serving"]["code_commit"]
    assert any("Baseline ranges" in note for note in status["notes"])


def test_holdings_keep_their_order(client: TestClient) -> None:
    hold(client, {2: 50, 1: 100}, [3])

    assert get(client, "/v1/holdings") == {
        "holdings": [{"cik": 2, "shares": 50.0}, {"cik": 1, "shares": 100.0}],
        "watchlist": [3],
    }


@pytest.mark.parametrize(
    "body",
    [
        {"holdings": [{"cik": 1, "shares": 10}], "watchlist": [1]},
        {"holdings": [{"cik": 99, "shares": 10}], "watchlist": []},
        {"holdings": [{"cik": 1, "shares": 0}], "watchlist": []},
    ],
)
def test_holdings_must_be_distinct_priced_companies_with_shares(
    client: TestClient, body: dict[str, Any]
) -> None:
    assert client.put("/v1/holdings", json=body).status_code == 422


def test_search_finds_tickers_and_names_as_of_the_moment(client: TestClient) -> None:
    before, after = at(date(2022, 3, 1), 22), at(date(2022, 7, 1), 22)

    assert get(client, "/v1/companies", before, query="obt") == [
        {"cik": 2, "symbol": "OBT", "name": "Old Beta Inc"}
    ]
    assert get(client, "/v1/companies", after, query="obt") == []
    assert get(client, "/v1/companies", after, query="beta") == [
        {"cik": 2, "symbol": "BET", "name": "Beta Inc"}
    ]
    assert get(client, "/v1/companies", at(date(2022, 2, 15), 22), query="gam") == []


def test_a_companys_baseline_ranges_scale_its_volatility(client: TestClient) -> None:
    detail = get(client, "/v1/companies/1", at(date(2022, 11, 15), 22))

    ranges = {(item["horizon_days"], item["coverage"]): item for item in detail["ranges"]}
    assert detail["price"]["session"] == "2022-11-15"
    assert ranges[(1, 0.8)]["upper"] == pytest.approx(1.2 * SIGMA)
    assert ranges[(5, 0.95)]["lower"] == pytest.approx(-2.0 * SIGMA * math.sqrt(5))
    assert {item["kind"] for item in detail["ranges"]} == {"baseline"}
    assert detail["industry"] == "Semiconductors"


def test_a_company_is_unknown_before_it_trades(client: TestClient) -> None:
    for path in ("/v1/companies/3", "/v1/companies/3/prices"):
        response = client.get(path, params={"as_of": "2022-02-15T22:00:00Z"})

        assert response.status_code == 404


def test_a_companys_prices_end_at_its_latest_close(client: TestClient) -> None:
    moment = at(date(2022, 11, 15), 22)
    detail = get(client, "/v1/companies/1", moment)

    history = get(client, "/v1/companies/1/prices", moment, sessions=21)

    assert len(history["closes"]) == 21
    assert history["closes"][-1] == detail["price"]


def test_a_new_listings_prices_start_at_its_listing(client: TestClient) -> None:
    history = get(client, "/v1/companies/3/prices", at(date(2022, 3, 10), 22))

    assert history["closes"][0]["session"] == serving_store.GAMMA_LISTED.isoformat()


def test_an_event_shows_only_the_disclosures_known_at_the_moment(client: TestClient) -> None:
    release = "0000000001-06"
    morning, noon = at(date(2022, 7, 28), 11), at(date(2022, 7, 28), 13)

    early = get(client, f"/v1/events/{release}", morning)["event"]
    later = get(client, f"/v1/events/{ALPHA_EXIT_COSTS}", noon)["event"]

    assert [item["accession"] for item in early["disclosures"]] == [release]
    assert early["material_kinds"] == []
    assert later["event_id"] == release
    assert [item["accession"] for item in later["disclosures"]] == [release, ALPHA_EXIT_COSTS]
    assert later["material_kinds"] == ["exit_costs"]
    assert (
        client.get(
            f"/v1/events/{ALPHA_EXIT_COSTS}", params={"as_of": morning.isoformat()}
        ).status_code
        == 404
    )


def test_officer_changes_awaiting_classification_are_not_events(client: TestClient) -> None:
    events = get(client, "/v1/events", at(date(2022, 12, 1), 22), cik=2)

    material = [event for event in events if event["event_class"] == "material"]
    assert [event["event_id"] for event in material] == [BETA_EXIT_COSTS]


def test_the_portfolio_values_holdings_and_ranges_them(client: TestClient) -> None:
    hold(client, {1: 100, 2: 50}, [3])

    portfolio = get(client, "/v1/portfolio", at(date(2022, 11, 15), 15))

    assert portfolio["session"] == "2022-11-14"
    entries = {entry["company"]["cik"]: entry for entry in portfolio["entries"]}
    assert entries[3]["relation"] == "watchlist"
    assert entries[3]["value"] is None
    assert sum(entries[cik]["weight"] for cik in (1, 2)) == pytest.approx(1)
    assert portfolio["value"] == pytest.approx(entries[1]["value"] + entries[2]["value"])
    assert len(portfolio["ranges"]) == 4
    assert portfolio["range_note"] is None
    assert entries[1]["next_event"]["estimated"]
    assert entries[1]["next_event"]["release_date"] > portfolio["session"]


def test_the_portfolio_history_values_todays_holdings_at_past_closes(client: TestClient) -> None:
    hold(client, {1: 100, 3: 10}, [2])
    moment = at(date(2022, 11, 15), 22)
    portfolio = get(client, "/v1/portfolio", moment)

    history = get(client, "/v1/portfolio/history", moment)

    assert history["values"][-1]["value"] == pytest.approx(portfolio["value"])
    assert history["values"][0]["session"] == serving_store.GAMMA_LISTED.isoformat()
    assert history["note"] is None


def test_a_portfolio_with_a_new_listing_withholds_its_range(client: TestClient) -> None:
    hold(client, {1: 100, 3: 10}, [])

    portfolio = get(client, "/v1/portfolio", at(date(2022, 4, 1), 22))

    assert portfolio["ranges"] == []
    assert "volatility" in portfolio["range_note"]


def test_the_calendar_lists_releases_of_companies_linked_to_holdings(client: TestClient) -> None:
    hold(client, {1: 100}, [])

    calendar = get(client, "/v1/calendar", at(date(2022, 1, 10), 12))

    assert calendar["sessions"] == [f"2022-01-{day}" for day in range(10, 15)]
    assert [
        (entry["event"]["company"]["cik"], entry["relation"], entry["via"]["cik"], entry["role"])
        for entry in calendar["entries"]
    ] == [(2, "linked", 1, "supplier")]
    assert {item["horizon_days"] for item in calendar["ranges"]} == {5}


def test_updates_are_releases_at_held_companies_since_a_moment(client: TestClient) -> None:
    hold(client, {2: 50}, [])
    since = at(date(2022, 9, 14), 0).isoformat()

    updates = get(client, "/v1/updates", at(date(2022, 9, 21), 0), since=since)["updates"]

    assert [(update["update_id"], update["relation"]) for update in updates] == [
        (BETA_EXIT_COSTS, "holding")
    ]


def test_a_watched_companys_urgency_is_as_if_it_were_held_at_an_equal_weight(
    client: TestClient,
) -> None:
    hold(client, {1: 100}, [2])
    since = at(date(2022, 7, 13), 0).isoformat()

    updates = get(client, "/v1/updates", at(date(2022, 7, 29), 0), since=since)["updates"]

    exposures = {
        (update["event"]["company"]["cik"], update["relation"]): update["urgency"]["exposure"]
        for update in updates
    }
    # Alpha and Beta have the same Baseline ranges, so only their weights differ: Alpha is the
    # whole portfolio, and Beta counts as one of two equal holdings.
    assert exposures[(2, "watchlist")] == pytest.approx(exposures[(1, "holding")] / 2)


def test_a_device_registers_its_push_token(client: TestClient, tmp_path: Path) -> None:
    device = {"push_token": "ExponentPushToken[abc]", "platform": "ios"}

    response = client.put("/v1/devices", json=device)

    assert response.status_code == 200, response.text
    assert DeviceStore(tmp_path / "state.sqlite").all() == [Device.model_validate(device)]
    for wrong in ({**device, "platform": "web"}, {**device, "push_token": ""}):
        assert client.put("/v1/devices", json=wrong).status_code == 422


def test_the_status_reports_the_live_loop_once_it_runs(client: TestClient, tmp_path: Path) -> None:
    assert get(client, "/v1/status")["live"] is None

    LiveState(tmp_path / "state.sqlite").record_poll(
        datetime(2026, 12, 16, 21, 5, tzinfo=UTC), None
    )

    live = get(client, "/v1/status")["live"]
    assert live == {
        "polled_at": "2026-12-16T21:05:00Z",
        "pushed_at": None,
        "error": None,
        "push_error": None,
    }


def test_the_pairing_link_opens_the_apps_connect_screen() -> None:
    link = pairing_link("http://192.168.1.20:8000", "a b&c")

    assert link == "disprop://connect?url=http%3A%2F%2F192.168.1.20%3A8000&token=a+b%26c"
