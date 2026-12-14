"""The API's model-table side: Links, Unnamed dependencies, Shock cards, Targets and classified
Events, and their absence before the model steps' run."""

from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from disprop.api.app import create_app
from disprop.api.publish import publish
from tests import serving_store
from tests.serving_store import ALPHA_JULY_RELEASE, GAMMA_SIX_K, REPORTS, at

TOKEN = "test-token"
MAY = at(date(2022, 5, 23), 12)


def _client(root: Path, *, model_tables: bool) -> TestClient:
    target = root / "serving.duckdb"
    publish(serving_store.build(root / "tables", model_tables=model_tables), target)
    app = create_app(token=TOKEN, serving=target, state=root / "state.sqlite")
    return TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    return _client(tmp_path_factory.mktemp("store"), model_tables=True)


@pytest.fixture(scope="module")
def bare(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    """The API before the model steps' run: their tables have no partitions."""
    return _client(tmp_path_factory.mktemp("bare"), model_tables=False)


def get(client: TestClient, path: str, moment: datetime) -> Any:
    response = client.get(path, params={"as_of": moment.isoformat()})
    assert response.status_code == 200, response.text
    return response.json()


def hold(client: TestClient, holdings: dict[int, float]) -> None:
    body = {"holdings": [{"cik": cik, "shares": n} for cik, n in holdings.items()], "watchlist": []}
    assert client.put("/v1/holdings", json=body).status_code == 200


def test_before_the_model_steps_run_the_network_and_cards_are_absent(bare: TestClient) -> None:
    assert get(bare, "/v1/companies/1", MAY)["network"] is None
    event = get(bare, f"/v1/events/{ALPHA_JULY_RELEASE}", at(date(2022, 7, 29), 12))
    assert (event["shock_card"], event["targets"]) == (None, None)
    six_k = bare.get(f"/v1/events/{GAMMA_SIX_K}", params={"as_of": "2022-08-11T12:00:00Z"})
    assert six_k.status_code == 404
    hold(bare, {1: 100})
    calendar = get(bare, "/v1/calendar", at(date(2022, 1, 10), 12))
    assert [
        (entry["event"]["company"]["cik"], entry["relation"]) for entry in calendar["entries"]
    ] == [(2, "moves_with")]


def test_links_are_seen_from_each_firm_with_each_sides_latest_attributes(
    client: TestClient,
) -> None:
    network = get(client, "/v1/companies/1", MAY)["network"]

    assert network["reports_read"] is True
    beta, gamma = network["links"]
    assert (beta["role"], beta["company"]["cik"], beta["since"]) == (
        "supplier",
        2,
        "2021-02-19T21:00:00Z",
    )
    # Alpha's 2022 report says limited sources and Beta's no longer names Alpha its largest
    # customer: each side's latest report counts, not the strongest ever stated.
    assert (beta["customer_dependency"], beta["supplier_dependency"], beta["revenue_share"]) == (
        "limited_sources",
        "significant_customer",
        None,
    )
    assert [evidence["accession"] for evidence in beta["evidence"]] == [
        accession for _, accession, _ in reversed(REPORTS)
    ]
    assert beta["evidence"][0]["url"].endswith("/2/000000000222k/0000000002-22-k-index.htm")
    assert (gamma["role"], gamma["prominence"], gamma["name"]) == (
        "competitor",
        "principal",
        "Gamma Holdings",
    )
    seen_from_beta = get(client, "/v1/companies/2", MAY)["network"]["links"]
    assert [(link["role"], link["company"]["cik"]) for link in seen_from_beta] == [("customer", 1)]


def test_an_external_entity_keeps_its_spelling_until_its_link_lapses(client: TestClient) -> None:
    def suppliers(moment: datetime) -> list[tuple[str, int | None]]:
        links = get(client, "/v1/companies/1", moment)["network"]["links"]
        return [
            (link["name"], link["company"] and link["company"]["cik"])
            for link in links
            if link["role"] == "supplier"
        ]

    assert suppliers(at(date(2022, 1, 10), 12)) == [
        ("Old Beta Inc", 2),
        ("Acme Supplies Inc.", None),
    ]
    # Alpha's 2022 report, accepted on 18 February, no longer names Acme.
    assert suppliers(MAY) == [("Old Beta Inc", 2)]


def test_unnamed_dependencies_come_from_the_latest_report_within_15_months(
    client: TestClient,
) -> None:
    def unnamed(moment: datetime) -> list[tuple[str, float]]:
        dependencies = get(client, "/v1/companies/1", moment)["network"]["unnamed_dependencies"]
        return [(item["label"], item["share"]) for item in dependencies]

    assert unnamed(at(date(2022, 1, 10), 12)) == []
    assert unnamed(MAY) == [("Customer A", 0.12)]
    assert unnamed(at(date(2022, 12, 1), 12)) == [("Customer A", 0.12)]
    # No report has renewed it 15 months after the one that stated it.
    assert unnamed(at(date(2023, 5, 19), 12)) == []


def test_a_firm_whose_reports_are_not_read_is_still_linked_by_others(client: TestClient) -> None:
    network = get(client, "/v1/companies/3", MAY)["network"]

    assert network["reports_read"] is False
    assert [(link["role"], link["company"]["cik"]) for link in network["links"]] == [
        ("competitor", 1)
    ]
    assert {event["company"]["cik"] for event in network["linked_events"]} == {1}


def test_the_shock_card_quotes_the_filing_and_judges_novelty_with_the_whole_event(
    client: TestClient,
) -> None:
    detail = get(client, f"/v1/events/{ALPHA_JULY_RELEASE}", at(date(2022, 7, 28), 12))
    card = detail["shock_card"]

    assert card["release_kind"] == "scheduled_release"
    demand, closure = card["statements"]
    assert (demand["quote"], demand["masked"], demand["subject"], demand["novelty"]) == (
        "Alpha Corp saw record Widget demand from Beta.",
        False,
        "Widget demand",
        "changed",
    )
    assert [party["company"]["cik"] for party in demand["counterparties"]] == [2]
    # A quote that did not read back from the filing is shown masked.
    assert (closure["quote"], closure["masked"]) == ("[Company] will close its Ohio plant.", True)
    assert [(figure["item"], figure["value"]) for figure in card["figures"]] == [
        ("eps_diluted_gaap", 1.25)
    ]
    assert [(item["item"], item["low"], item["high"]) for item in card["guidance"]] == [
        ("revenue", 4.3e9, 4.5e9)
    ]


def test_an_events_targets_are_its_sources_linked_listed_firms(client: TestClient) -> None:
    targets = get(client, f"/v1/events/{ALPHA_JULY_RELEASE}", at(date(2022, 7, 28), 12))["targets"]

    assert [(target["link"]["role"], target["link"]["company"]["cik"]) for target in targets] == [
        ("supplier", 2),
        ("competitor", 3),
    ]
    assert {item["horizon_days"] for item in targets[0]["ranges"]} == {1, 5}


def test_a_classified_six_k_is_an_earnings_event(client: TestClient) -> None:
    event = get(client, f"/v1/events/{GAMMA_SIX_K}", at(date(2022, 8, 11), 12))["event"]

    assert event["event_class"] == "earnings"
    assert [(item["form"], item["items"]) for item in event["disclosures"]] == [("6-K", [])]
    # The release's dateline, the day before its filing, is when the market could first react.
    assert (event["event_date"], event["day0"]) == ("2022-08-09", "2022-08-09")


def _updates(client: TestClient, since: datetime, moment: datetime) -> list[dict[str, Any]]:
    response = client.get(
        "/v1/updates", params={"since": since.isoformat(), "as_of": moment.isoformat()}
    )
    assert response.status_code == 200, response.text
    return response.json()["updates"]


def test_releases_at_companies_linked_to_a_holding_are_updates_through_the_link(
    client: TestClient,
) -> None:
    hold(client, {1: 100})
    # Friday 29 July 2022 at midnight UTC: the market opens 14.5 hours later.
    moment = at(date(2022, 7, 29), 0)

    updates = _updates(client, at(date(2022, 7, 13), 0), moment)

    assert [
        (update["event"]["company"]["cik"], update["relation"], update["role"])
        for update in updates
    ] == [(1, "holding", None), (1, "holding", None), (2, "linked", "supplier")]
    alpha, beta = updates[0]["urgency"], updates[2]["urgency"]
    assert updates[2]["via"]["cik"] == 1
    # Alpha names Beta among limited sources, a Link weight of 0.75.
    assert beta["exposure"] == pytest.approx(0.75 * alpha["exposure"])
    assert beta["hours_to_session"] == 14.5
    assert beta["value"] == pytest.approx(beta["exposure"] * 0.5 ** (14.5 / 12))
