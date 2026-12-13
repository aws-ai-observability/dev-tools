"""Entry point for the ``agentic-observability-aws`` command."""

from __future__ import annotations

import typer

from agentic_observability_aws import __version__
from agentic_observability_aws.cli import collector, doctor, reliability, telemetry

app = typer.Typer(
    name="agentic-observability-aws",
    help="AWS-first OpenTelemetry toolkit for agentic AI telemetry.",
    no_args_is_help=True,
    add_completion=False,
)
app.add_typer(telemetry.app, name="telemetry")
app.add_typer(collector.app, name="collector")
app.add_typer(doctor.app, name="doctor")
app.add_typer(reliability.app, name="reliability")


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the version and exit.",
    ),
) -> None:
    """AWS-first OpenTelemetry toolkit for agentic AI telemetry."""


if __name__ == "__main__":  # pragma: no cover
    app()
