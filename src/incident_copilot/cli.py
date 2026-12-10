"""Interface de linha de comando do incident-copilot."""

from typing import Annotated

import typer

from incident_copilot import __version__

app = typer.Typer(help="Copiloto que diagnostica falhas de CI com modelos gratuitos.")


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_version_callback,
            is_eager=True,
            help="Mostra a versão e sai.",
        ),
    ] = False,
) -> None:
    """Ponto de entrada; os subcomandos entram nas próximas tarefas."""
