from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from disprop.api.app import create_app, openapi_document

TOKEN = "test-token"
SHARED = Path(__file__).parents[1] / "packages" / "shared"


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(token=TOKEN), headers={"Authorization": f"Bearer {TOKEN}"})


def test_requests_need_the_device_token(client: TestClient) -> None:
    assert client.get("/v1/status").status_code == 200
    assert client.get("/v1/status", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/v1/status", headers={"Authorization": ""}).status_code == 401


def test_the_api_needs_a_token_to_start() -> None:
    with pytest.raises(ValueError, match="DISPROP_API_TOKEN"):
        create_app(token="")


def test_the_committed_schema_is_current() -> None:
    committed = (SHARED / "openapi.json").read_text()
    assert committed == openapi_document(), "the API changed: run `pnpm generate`"
