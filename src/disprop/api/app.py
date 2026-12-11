"""The FastAPI application: a versioned router behind the device token."""

import json
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, status
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

API_VERSION = "1"

_bearer = HTTPBearer(auto_error=False, description="The device token (ADR-0021).")


def _authorize(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> None:
    token: str = request.app.state.token
    if credentials is None or not secrets.compare_digest(credentials.credentials, token):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "a valid device token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )


class Status(BaseModel):
    api_version: str


def _operation_id(route: APIRoute) -> str:
    return route.name


def create_app(*, token: str) -> FastAPI:
    if not token:
        raise ValueError("the API needs a device token: set DISPROP_API_TOKEN")
    app = FastAPI(
        title="Disclosure Propagation",
        version=API_VERSION,
        generate_unique_id_function=_operation_id,
    )
    app.state.token = token
    router = APIRouter(prefix=f"/v{API_VERSION}", dependencies=[Depends(_authorize)])

    @router.get("/status")
    def get_status() -> Status:
        return Status(api_version=API_VERSION)

    app.include_router(router)
    return app


def openapi_document() -> str:
    """The API's OpenAPI schema as committed in `packages/shared`, from which the client is
    generated."""
    schema = create_app(token="schema").openapi()
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"
