from datetime import date

import httpx
import polars as pl

from disprop.http import HttpClient
from disprop.sources.alpaca import AlpacaClient


def test_daily_bars_follow_pages_and_date_bars_by_eastern_session() -> None:
    requests: list[httpx.Request] = []
    pages = iter(
        [
            {
                "bars": {
                    "FB": [
                        {
                            "t": "2022-06-08T04:00:00Z",
                            "o": 1,
                            "h": 2,
                            "l": 0.5,
                            "c": 1.5,
                            "v": 10,
                            "n": 3,
                            "vw": 1.2,
                        },
                    ]
                },
                "next_page_token": "next",
            },
            {
                "bars": {
                    "FB": [
                        {
                            "t": "2022-12-09T05:00:00Z",
                            "o": 1,
                            "h": 2,
                            "l": 0.5,
                            "c": 1.6,
                            "v": 11,
                            "n": 4,
                            "vw": 1.3,
                        },
                    ]
                },
                "next_page_token": None,
            },
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=next(pages))

    http = HttpClient(user_agent="t", limits={}, transport=httpx.MockTransport(handler))
    bars = AlpacaClient(http, "key", "secret").daily_bars(
        ["FB"], date(2022, 1, 1), date(2022, 12, 31), asof=date(2022, 6, 1)
    )

    assert bars.get_column("session").to_list() == [date(2022, 6, 8), date(2022, 12, 9)]
    assert bars.get_column("close").to_list() == [1.5, 1.6]
    assert bars.schema["volume"] == pl.Int64()
    first, second = requests
    assert first.headers["APCA-API-KEY-ID"] == "key"
    assert first.url.params["feed"] == "sip"
    assert first.url.params["adjustment"] == "raw"
    assert first.url.params["asof"] == "2022-06-01"
    assert "page_token" not in first.url.params
    assert second.url.params["page_token"] == "next"


def test_corporate_actions_are_normalized_across_kinds() -> None:
    pages = iter(
        [
            {
                "corporate_actions": {
                    "cash_dividends": [
                        {
                            "id": "d",
                            "symbol": "ABC",
                            "cusip": "03073E105",
                            "ex_date": "2016-02-18",
                            "rate": 0.34,
                            "special": False,
                            "foreign": False,
                        },
                    ],
                    "name_changes": [
                        {
                            "id": "n",
                            "old_symbol": "ABC",
                            "new_symbol": "COR",
                            "old_cusip": "03073E105",
                            "new_cusip": "03073E105",
                            "process_date": "2023-08-30",
                        },
                    ],
                },
                "next_page_token": "next",
            },
            {
                "corporate_actions": {
                    "spin_offs": [
                        {
                            "id": "s",
                            "source_symbol": "GE",
                            "source_cusip": "369604301",
                            "source_rate": 1,
                            "new_symbol": "GEHC",
                            "new_cusip": "36266G107",
                            "new_rate": 0.33333,
                            "ex_date": "2023-01-04",
                        },
                    ],
                    "stock_mergers": [
                        {
                            "id": "m",
                            "acquiree_symbol": "XLNX",
                            "acquiree_rate": 1,
                            "acquirer_symbol": "AMD",
                            "acquirer_rate": 1.7234,
                            "effective_date": "2022-02-14",
                        },
                    ],
                },
                "next_page_token": None,
            },
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=next(pages))

    http = HttpClient(user_agent="t", limits={}, transport=httpx.MockTransport(handler))
    actions = AlpacaClient(http, "key", "secret").corporate_actions(
        date(2016, 1, 1), date(2026, 1, 1)
    )

    rows = {row["id"]: row for row in actions.iter_rows(named=True)}
    assert rows["d"]["kind"] == "cash_dividend" and rows["d"]["rate"] == 0.34
    assert (rows["n"]["symbol"], rows["n"]["new_symbol"]) == ("ABC", "COR")
    assert rows["n"]["effective_date"] == date(2023, 8, 30)
    assert (rows["s"]["symbol"], rows["s"]["new_symbol"], rows["s"]["new_rate"]) == (
        "GE",
        "GEHC",
        0.33333,
    )
    assert (rows["m"]["symbol"], rows["m"]["new_symbol"]) == ("XLNX", "AMD")
    assert (rows["m"]["old_rate"], rows["m"]["new_rate"]) == (1.0, 1.7234)
