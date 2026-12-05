from datetime import UTC, datetime

import httpx
import orjson

from disprop.http import HttpClient
from disprop.sources import wayback


def test_monthly_captures_and_parsing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["collapse"] == "timestamp:6"
        assert request.url.params["from"] == request.url.params["to"] == "2018"
        rows = [["urlkey", "timestamp"], ["gov,sec)/x", "20180301120000"]]
        return httpx.Response(200, content=orjson.dumps(rows))

    http = HttpClient(user_agent="t", limits={}, transport=httpx.MockTransport(handler))
    assert wayback.monthly_captures(http, wayback.COMPANY_TICKERS, 2018) == ["20180301120000"]
    assert wayback.captured_at("20180301120000") == datetime(2018, 3, 1, 12, tzinfo=UTC)
    assert wayback.capture_url("20180301120000", "https://x/y.json") == (
        "http://web.archive.org/web/20180301120000id_/https://x/y.json"
    )
    content = orjson.dumps(
        {
            "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
            "1": {"cik_str": 5, "ticker": "", "title": "No ticker"},
        }
    )
    assert wayback.parse_company_tickers(content) == [
        {"cik": 320193, "ticker": "AAPL", "title": "Apple Inc."}
    ]


def test_parsing_tolerates_a_byte_order_mark() -> None:
    content = b"\xef\xbb\xbf" + orjson.dumps({"0": {"cik_str": 1, "ticker": "A", "title": "T"}})
    assert wayback.parse_company_tickers(content) == [{"cik": 1, "ticker": "A", "title": "T"}]
