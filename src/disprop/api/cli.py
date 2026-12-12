"""Command line for the API: `uv run disprop api --help`."""

from pathlib import Path
from typing import Annotated
from urllib.parse import urlencode

import typer

app = typer.Typer(
    no_args_is_help=True, help="The app's API: its serving database, its schema and its server."
)


@app.command()
def publish() -> None:
    """Publish the serving database from the pipeline's tables."""
    from disprop.api.publish import publish as publish_serving
    from disprop.api.settings import ApiSettings
    from disprop.tables import Tables

    settings = ApiSettings()
    published = publish_serving(Tables(settings.tables_dir), settings.serving_path)
    for table, rows in published.rows.items():
        typer.echo(f"{table:<22} {rows:>12,} rows")
    size = published.path.stat().st_size / 2**20
    typer.echo(f"{published.path}: {size:,.0f} MB in {published.seconds:.0f} s")


@app.command()
def schema(
    output: Annotated[Path, typer.Option("--output", "-o", help="Where to write it.")],
) -> None:
    """Write the OpenAPI schema that the TypeScript client is generated from."""
    from disprop.api.app import openapi_document

    output.write_text(openapi_document())


@app.command()
def pair(
    address: Annotated[
        str, typer.Option(help="The API's address as the phone reaches it.")
    ] = "http://127.0.0.1:8000",
) -> None:
    """Print the link that connects the app to this API, device token included."""
    from disprop.api.settings import ApiSettings

    settings = ApiSettings()
    if settings.api_token is None:
        raise typer.BadParameter("set DISPROP_API_TOKEN first")
    typer.echo(pairing_link(address, settings.api_token.get_secret_value()))


def pairing_link(address: str, token: str) -> str:
    """The app's link that opens its Connect screen for an API."""
    return f"disprop://connect?{urlencode({'url': address, 'token': token})}"


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="The address to listen on.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="The port to listen on.")] = 8000,
) -> None:
    """Serve the API."""
    import uvicorn

    from disprop.api.app import create_app
    from disprop.api.settings import ApiSettings

    settings = ApiSettings()
    token = settings.api_token.get_secret_value() if settings.api_token else ""
    app = create_app(token=token, serving=settings.serving_path, state=settings.state_path)
    uvicorn.run(app, host=host, port=port)
