"""The answers that rest on the Predictive track and on the Context feeds, and what stands in for
them before there are any."""

from datetime import date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests import serving_store
from tests.serving_store import ALPHA_JULY_RELEASE, at
from tests.test_api_leakage import client_for


@pytest.fixture(scope="module")
def after(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    root = tmp_path_factory.mktemp("after")
    return client_for(serving_store.build(root / "tables", forecasts=True), root)


@pytest.fixture(scope="module")
def before(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    root = tmp_path_factory.mktemp("before")
    return client_for(serving_store.build(root / "tables"), root)


def _get(client: TestClient, path: str, moment: datetime) -> Any:
    response = client.get(f"/v1/{path}", params={"as_of": moment.isoformat()})
    assert response.status_code == 200, response.text
    return response.json()


def test_an_event_shows_its_forecasts_and_what_came_of_them_once_known(after: TestClient) -> None:
    path = f"events/{ALPHA_JULY_RELEASE}"
    morning = _get(after, path, at(date(2022, 7, 28), 13))
    [own] = morning["forecasts"]
    assert (own["moment"], own["outcome"], own["expected"]) == ("release", "source_reaction", 0.03)
    assert own["realized"] is None and own["drivers"][0]["impact"] == 0.001
    [beta] = [target for target in morning["targets"] if target["link"]["name"] == "Beta Inc"]
    [transfer] = beta["forecasts"]
    assert transfer["realized"] is None and transfer["upper_80"] == pytest.approx(0.04)
    # Seven months of ten forecasts a session in its Calibration group, four in five held.
    assert transfer["group_forecasts"] > 1_000
    assert transfer["group_coverage"] == pytest.approx(0.8)

    evening = _get(after, path, at(date(2022, 7, 29), 2))
    assert evening["forecasts"][0]["realized"] == 0.02
    [beta] = [target for target in evening["targets"] if target["link"]["name"] == "Beta Inc"]
    assert [one["outcome"] for one in beta["forecasts"]] == ["transfer", "drift_5"]
    assert [one["realized"] for one in beta["forecasts"]] == [0.015, None]


def test_the_urgency_of_a_forecast_event_is_its_change_to_the_portfolio(
    after: TestClient, before: TestClient
) -> None:
    moment = at(date(2022, 7, 27), 22)
    [forecast] = _get(after, "updates", moment)["updates"]
    [plain] = _get(before, "updates", moment)["updates"]
    assert (forecast["urgency"]["kind"], plain["urgency"]["kind"]) == ("impact", "baseline")
    assert forecast["urgency"]["exposure"] == plain["urgency"]["exposure"]
    portfolio = _get(after, "portfolio", moment)
    weights = {entry["company"]["cik"]: entry["weight"] for entry in portfolio["entries"]}
    day = next(
        one for one in portfolio["ranges"] if (one["horizon_days"], one["coverage"]) == (1, 0.8)
    )
    effect = weights[1] * 0.03 + weights[2] * 0.01
    wait = 0.5 ** (forecast["urgency"]["hours_to_session"] / 12)
    assert forecast["urgency"]["value"] == pytest.approx(effect / day["upper"] * wait)


def test_exposure_names_the_companies_behind_the_holdings(
    after: TestClient, before: TestClient
) -> None:
    # Alpha and Beta are held; Gamma competes with Alpha, by its report of February 2022.
    plain = _get(before, "exposure", at(date(2022, 9, 1), 12))
    assert plain["kind"] == "baseline" and plain["favorable"] is None
    [gamma] = plain["sources"]
    assert gamma["company"]["cik"] == 3 and gamma["expected"] is None and gamma["reach"] > 0
    assert [(path["holding"]["cik"], path["role"]) for path in gamma["paths"]] == [
        (1, "competitor")
    ]
    assert _get(before, "exposure", at(date(2021, 1, 20), 12))["note"].startswith("No filing")


def test_an_open_event_elsewhere_reaches_the_portfolio(after: TestClient) -> None:
    moment = at(date(2022, 11, 15), 12)
    found = _get(after, "exposure", moment)
    weight = next(
        entry["weight"]
        for entry in _get(after, "portfolio", moment)["entries"]
        if entry["company"]["cik"] == 1
    )
    assert found["kind"] == "impact" and found["favorable"] == 0
    assert found["unfavorable"] == pytest.approx(-0.02 * weight)
    # Closed once its outcome is known.
    assert _get(after, "exposure", at(date(2022, 11, 15), 22))["unfavorable"] == 0


def test_the_track_record_starts_as_the_baseline_ranges(
    after: TestClient, before: TestClient
) -> None:
    moment = at(date(2022, 6, 1), 12)
    plain = _get(before, "track-record", moment)
    assert plain["kind"] == "baseline" and plain["logged"] == 0
    overall = [one for one in plain["groups"] if one["group"] == "All companies"]
    assert [(one["horizon_days"], one["nominal"]) for one in overall] == [
        (1, 0.8), (1, 0.95), (5, 0.8), (5, 0.95),
    ]  # fmt: skip
    assert overall[0]["coverage"] == pytest.approx(0.8)
    sizes = {one["group"]: one["coverage"] for one in plain["groups"] if one["nominal"] == 0.8}
    assert sizes["Smaller companies"] == pytest.approx(0.79)
    # A point once a year of months is behind it.
    assert plain["history"][0]["month"] == "2021-12-31"

    impact = _get(after, "track-record", moment)
    assert impact["kind"] == "impact"
    everything = [one for one in impact["groups"] if one["group"] == "All forecasts"]
    assert everything[0]["coverage"] == pytest.approx(0.8)
    company = _get(before, "companies/1", moment)["track_record"]
    assert {one["group"] for one in company} == {"Mid-sized companies"} and len(company) == 4


def test_the_calendar_feed_gives_the_date_consensus_and_implied_move(before: TestClient) -> None:
    moment = at(date(2022, 10, 21), 12)
    entries = {
        entry["event"]["company"]["cik"]: entry
        for entry in _get(before, "calendar", moment)["entries"]
    }
    alpha = entries[1]["event"]
    assert alpha["release_date"] == "2022-10-27" and not alpha["estimated"]
    assert alpha["consensus"] == {"eps": 1.1, "revenue": 4.0e9, "feed": "finnhub"}
    assert alpha["implied_move"]["move"] == 0.06 and alpha["time_of_day"] == "after_close"
    # Before the calendar was fetched, the date is an estimate.
    early = _get(before, "companies/1", at(date(2022, 10, 19), 12))["next_event"]
    assert early["estimated"] and early["consensus"] is None
    # After the release the last calendar before it says what was expected.
    released = _get(before, "events/0000000001-07", at(date(2022, 10, 28), 2))
    assert released["consensus"]["eps"] == 1.2


def test_the_week_adds_forecast_releases_to_the_portfolios_range(after: TestClient) -> None:
    # Gamma's Event of the evening before is expected to cost Alpha 2%.
    moment = at(date(2022, 11, 15), 12)
    week = _get(after, "calendar", moment)
    [eighty, stress] = week["ranges"]
    assert eighty["kind"] == stress["kind"] == "impact"
    assert eighty["expected"] < 0 and stress["lower"] < eighty["lower"] < eighty["expected"]
    [plain, _] = _get(after, "calendar", at(date(2022, 11, 15), 22))["ranges"]
    assert plain["kind"] == "baseline"
    assert eighty["upper"] - eighty["lower"] > plain["upper"] - plain["lower"]


def test_a_stated_share_of_revenue_is_a_fraction(before: TestClient) -> None:
    links = _get(before, "companies/2", at(date(2021, 6, 1), 12))["network"]["links"]
    [alpha] = [link for link in links if link["name"] == "Alpha Corp"]
    # Beta says Alpha brings 30% of its revenue, which leaves room below the full weight.
    assert alpha["revenue_share"] == pytest.approx(0.3) and alpha["weight"] == 1.0
    unnamed = _get(before, "companies/1", at(date(2022, 6, 1), 12))["network"]
    assert unnamed["unnamed_dependencies"][0]["share"] == pytest.approx(0.12)
