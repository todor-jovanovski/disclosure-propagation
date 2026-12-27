"""Command line for the live system: `uv run disprop live --help`."""

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated

import typer

if TYPE_CHECKING:
    from disprop.api.settings import ApiSettings
    from disprop.live.push import ExpoPush

app = typer.Typer(
    no_args_is_help=True,
    help="The live system: polling EDGAR, publishing and waking the devices (spec 15).",
)

# Expo answers quickly or not at all; a long retry budget would only hold up the loop.
PUSH_RETRIES = 2


def _pusher(settings: "ApiSettings") -> "ExpoPush":
    from disprop.http import HttpClient
    from disprop.live.push import ExpoPush

    token = settings.expo_access_token
    http = HttpClient(user_agent="disprop", limits={}, max_retries=PUSH_RETRIES)
    return ExpoPush(http, token.get_secret_value() if token else None)


@app.command()
def run(
    cycles: Annotated[
        int | None, typer.Option(help="Stop after this many cycles; by default, never.")
    ] = None,
) -> None:
    """Poll EDGAR, publish what is new and wake the devices; refresh prices nightly."""
    from disprop.api.settings import ApiSettings
    from disprop.live.loop import LiveLoop, LoopRunningError

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = ApiSettings()
    try:
        LiveLoop(settings, _pusher(settings)).run(cycles)
    except LoopRunningError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None


@app.command()
def forecast(
    cycles: Annotated[
        int | None, typer.Option(help="Stop after this many cycles; by default, never.")
    ] = None,
) -> None:
    """Read new Events with the Research model, forecast them and log each forecast, beside
    `run`."""
    from disprop.api.settings import ApiSettings
    from disprop.live.forecasts import ForecastLoop
    from disprop.live.loop import LoopRunningError
    from disprop.preregistration import HoldoutClosedError, NotFrozenError, require_opened

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        require_opened()
        ForecastLoop(ApiSettings()).run(cycles)
    except (LoopRunningError, NotFrozenError, HoldoutClosedError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None


@app.command()
def push() -> None:
    """Wake every registered device now, to check that pushes reach them."""
    from disprop.api.settings import ApiSettings
    from disprop.api.state import DeviceStore, LiveState

    settings = ApiSettings()
    devices = DeviceStore(settings.state_path).all()
    if not devices:
        raise typer.BadParameter(
            "no device has registered: open the app once it can receive pushes"
        )
    now = datetime.now(UTC)
    tickets = _pusher(settings).send(devices, now)
    LiveState(settings.state_path).record_push(
        now, [], [(ticket.push_token, ticket.ticket_id, ticket.error) for ticket in tickets]
    )
    for device, ticket in zip(devices, tickets, strict=True):
        outcome = f"ticket {ticket.ticket_id}" if ticket.ticket_id else f"refused: {ticket.error}"
        typer.echo(f"{device.platform:<8} {outcome}")


@app.command()
def check() -> None:
    """Print what the live system should be looked at for, and fail if there is anything."""
    from disprop.api.alerts import alerts
    from disprop.api.serving import Serving
    from disprop.api.settings import ApiSettings
    from disprop.api.state import LiveState

    settings = ApiSettings()
    view = Serving(settings.serving_path).view()
    try:
        found = alerts(view, LiveState(settings.state_path).status(), view.moment)
    finally:
        view.close()
    for alert in found:
        typer.echo(alert)
    if found:
        raise typer.Exit(1)
    typer.echo("all well")


@app.command()
def status() -> None:
    """The live loop's latest poll and push, the registered devices and the open filing dates."""
    from disprop.api.settings import ApiSettings
    from disprop.api.state import DeviceStore, LiveState
    from disprop.live.loop import LiveLoop
    from disprop.steps.live import open_days

    settings = ApiSettings()
    live = LiveState(settings.state_path).status()
    if live is None:
        typer.echo("the live loop has never run")
    else:
        typer.echo(f"polled at  {live.polled_at}")
        typer.echo(f"pushed at  {live.pushed_at}")
        if live.push_error:
            typer.echo(f"no device reached: {live.push_error}")
        if live.error:
            typer.echo(f"failing:   {live.error}")
    devices = DeviceStore(settings.state_path).all()
    typer.echo(f"devices    {', '.join(device.platform for device in devices) or 'none'}")
    runner = LiveLoop(settings, None).runner()
    typer.echo(f"open dates {', '.join(open_days(runner.context)) or 'none'}")
