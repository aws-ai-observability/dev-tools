"""``collector ottl``: generate Collector ``transform`` statements (backlog V-12)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from agentic_observability_aws.core.specs import DEFAULT_MAPPING
from agentic_observability_aws.integrations.collector import ottl

app = typer.Typer(help="OpenTelemetry Collector helpers.", no_args_is_help=True)


@app.command("ottl")
def ottl_cmd(
    mapping: Annotated[str, typer.Option(help="Mapping profile name.")] = DEFAULT_MAPPING,
    write: Annotated[
        Path | None,
        typer.Option(help="Update the generated region of this Collector config in place."),
    ] = None,
    check: Annotated[
        Path | None,
        typer.Option(help="Exit 1 if this Collector config's generated region is out of date."),
    ] = None,
) -> None:
    """Print the transform/genai processor block generated from a mapping file."""
    if write is not None:
        changed = ottl.write(write, mapping)
        typer.echo(f"{write}: {'updated' if changed else 'already up to date'}", err=True)
        return
    if check is not None:
        text = check.read_text(encoding="utf-8")
        if ottl.splice(text, ottl.render_for(mapping)) != text:
            typer.echo(f"{check}: generated OTTL is out of date; run with --write", err=True)
            raise typer.Exit(1)
        typer.echo(f"{check}: up to date", err=True)
        return
    typer.echo(ottl.render_for(mapping), nl=False)
