"""Command line for the API: `uv run disprop api --help`."""

from pathlib import Path
from typing import Annotated

import typer

app = typer.Typer(no_args_is_help=True, help="The app's API: its schema and its server.")


@app.command()
def schema(
    output: Annotated[Path, typer.Option("--output", "-o", help="Where to write it.")],
) -> None:
    """Write the OpenAPI schema that the TypeScript client is generated from."""
    from disprop.api.app import openapi_document

    output.write_text(openapi_document())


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
    uvicorn.run(create_app(token=token), host=host, port=port)
