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
    assert first.url.params["adjustment"] == "all"
    assert first.url.params["asof"] == "2022-06-01"
    assert "page_token" not in first.url.params
    assert second.url.params["page_token"] == "next"
