"""The FastAPI application: a versioned router behind the device token.

Every endpoint that reads the serving database takes `as_of`, the moment to answer as of, by default
now; the holdings are the user's current ones at every moment.
"""

import json
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from disprop.api import forecasts, models, responses
from disprop.api.serving import Serving, ServingUnavailableError, View, aware
from disprop.api.state import DeviceStore, HoldingsStore, LiveState

API_VERSION = "1"
SEARCH_LIMIT = 20
# A year of sessions by default, five at most.
HISTORY_SESSIONS = 252
MAX_HISTORY_SESSIONS = 1260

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


def _view(
    request: Request,
    as_of: Annotated[
        datetime | None,
        Query(description="The moment to answer as of, by default now; without a zone, UTC."),
    ] = None,
) -> Iterator[View]:
    serving: Serving = request.app.state.serving
    view = serving.view(as_of)
    try:
        yield view
    finally:
        view.close()


def _current(request: Request) -> Iterator[View]:
    serving: Serving = request.app.state.serving
    view = serving.view()
    try:
        yield view
    finally:
        view.close()


def _holdings_store(request: Request) -> HoldingsStore:
    return request.app.state.holdings


def _device_store(request: Request) -> DeviceStore:
    return request.app.state.devices


HistorySessions = Annotated[
    int,
    Query(
        ge=2,
        le=MAX_HISTORY_SESSIONS,
        description="How many of the latest closed sessions to cover.",
    ),
]
AsOf = Annotated[View, Depends(_view)]
Current = Annotated[View, Depends(_current)]
Store = Annotated[HoldingsStore, Depends(_holdings_store)]
Devices = Annotated[DeviceStore, Depends(_device_store)]


def _not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} is not known at that moment")


def _operation_id(route: APIRoute) -> str:
    return route.name


def create_app(*, token: str, serving: Path, state: Path) -> FastAPI:
    if not token:
        raise ValueError("the API needs a device token: set DISPROP_API_TOKEN")
    app = FastAPI(
        title="Disclosure Propagation",
        version=API_VERSION,
        generate_unique_id_function=_operation_id,
    )
    app.state.token = token
    app.state.serving = Serving(serving)
    app.state.holdings = HoldingsStore(state)
    app.state.devices = DeviceStore(state)
    app.state.live = LiveState(state)

    @app.exception_handler(ServingUnavailableError)
    def _unavailable(_: Request, error: ServingUnavailableError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status.HTTP_503_SERVICE_UNAVAILABLE)

    router = APIRouter(prefix=f"/v{API_VERSION}", dependencies=[Depends(_authorize)])

    @router.get("/status")
    def get_status(view: Current, request: Request) -> models.Status:
        live: LiveState = request.app.state.live
        return responses.status(view, API_VERSION, live.status())

    @router.get("/companies")
    def search_companies(
        view: AsOf,
        query: Annotated[str, Query(min_length=1, description="A ticker or part of a name.")],
    ) -> list[models.Company]:
        return view.search(query, SEARCH_LIMIT)

    @router.get("/companies/{cik}", responses={404: {}})
    def get_company(view: AsOf, cik: int) -> models.CompanyDetail:
        detail = responses.company_detail(view, cik)
        if detail is None:
            raise _not_found("the company")
        return detail

    @router.get("/companies/{cik}/prices", responses={404: {}})
    def get_company_prices(
        view: AsOf, cik: int, sessions: HistorySessions = HISTORY_SESSIONS
    ) -> models.PriceHistory:
        history = responses.price_history(view, cik, sessions)
        if history is None:
            raise _not_found("the company")
        return history

    @router.get("/holdings")
    def get_holdings(store: Store) -> models.Holdings:
        return store.read()

    @router.put("/holdings", responses={422: {}})
    def put_holdings(view: Current, store: Store, holdings: models.Holdings) -> models.Holdings:
        ciks = [position.cik for position in holdings.holdings] + holdings.watchlist
        if len(set(ciks)) < len(ciks):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "a company is listed more than once"
            )
        unknown = sorted(set(ciks) - view.known_ciks(ciks))
        if unknown:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"companies without prices: {unknown}"
            )
        store.replace(holdings)
        return store.read()

    @router.put("/devices", responses={422: {}})
    def put_device(devices: Devices, device: models.Device) -> models.Device:
        """Register this device's push token, so that the live pipeline wakes it when updates
        arrive; the app registers on every launch, since the token can change."""
        devices.register(device, datetime.now(UTC))
        return device

    @router.get("/portfolio")
    def get_portfolio(view: AsOf, store: Store) -> models.Portfolio:
        return responses.portfolio(view, store.read())

    @router.get("/portfolio/history")
    def get_portfolio_history(
        view: AsOf, store: Store, sessions: HistorySessions = HISTORY_SESSIONS
    ) -> models.PortfolioHistory:
        return responses.portfolio_history(view, store.read(), sessions)

    @router.get("/calendar")
    def get_calendar(view: AsOf, store: Store) -> models.Calendar:
        return responses.calendar(view, store.read())

    @router.get("/exposure")
    def get_exposure(view: AsOf, store: Store) -> models.Exposure:
        return responses.exposure(view, store.read())

    @router.get("/track-record")
    def get_track_record(view: AsOf) -> models.TrackRecord:
        return forecasts.track_record(view)

    @router.get("/events")
    def list_events(
        view: AsOf,
        store: Store,
        cik: Annotated[
            list[int] | None,
            Query(description="The companies, by default the held and watched ones."),
        ] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> list[models.Event]:
        if cik is None:
            holdings = store.read()
            cik = [position.cik for position in holdings.holdings] + holdings.watchlist
        return view.events(cik)[:limit]

    @router.get("/events/{event_id}", responses={404: {}})
    def get_event(view: AsOf, event_id: str) -> models.EventDetail:
        detail = responses.event_detail(view, event_id)
        if detail is None:
            raise _not_found("the Event")
        return detail

    @router.get("/updates")
    def list_updates(
        view: AsOf,
        store: Store,
        since: Annotated[
            datetime | None,
            Query(description="Only what became known after this, by default the past day."),
        ] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> models.Updates:
        after = view.moment - timedelta(days=1) if since is None else aware(since)
        return responses.updates(view, store.read(), after, limit)

    app.include_router(router)
    return app


def openapi_document() -> str:
    """The API's OpenAPI schema as committed in `packages/shared`, from which the client is
    generated."""
    unused = Path("unused")
    schema = create_app(token="schema", serving=unused, state=unused).openapi()
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"
