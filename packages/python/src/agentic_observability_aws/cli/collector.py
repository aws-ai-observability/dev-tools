"""``collector ottl | config``: generate Collector statements and configs (backlog V-12, E-02)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from agentic_observability_aws.core.specs import DEFAULT_MAPPING
from agentic_observability_aws.integrations.collector import config as collector_config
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


@app.command("config")
def config_cmd(
    backend: Annotated[
        list[str] | None,
        typer.Option(
            "--backend",
            "-b",
            help=(
                "Backend to export to; repeat to fan out. "
                f"One of: {', '.join(collector_config.BACKENDS)}."
            ),
        ),
    ] = None,
    keep_content: Annotated[
        bool,
        typer.Option(
            "--keep-content",
            help="Leave out the redaction processors: content reaches every backend.",
        ),
    ] = False,
    mapping: Annotated[str, typer.Option(help="Mapping profile name.")] = DEFAULT_MAPPING,
    tail_sampling: Annotated[
        bool,
        typer.Option(
            "--tail-sampling",
            help="Keep errors, slow, anomalous and costly AI traces plus a 10% baseline.",
        ),
    ] = False,
    write: Annotated[Path | None, typer.Option(help="Write the config to this file.")] = None,
    check: Annotated[
        bool,
        typer.Option(
            "--check",
            help="Exit 1 if a generated config differs from what its header regenerates.",
        ),
    ] = False,
    files: Annotated[
        list[Path] | None, typer.Argument(help="Generated configs to check (with --check).")
    ] = None,
) -> None:
    """Print a Collector config that routes agent telemetry to one or more backends."""
    try:
        if check:
            if not files:
                typer.echo("error: --check needs one or more config files", err=True)
                raise typer.Exit(2)
            stale = [p for p in files if not collector_config.is_current(p)]
            for p in files:
                typer.echo(f"{p}: {'out of date' if p in stale else 'up to date'}", err=True)
            if stale:
                typer.echo(
                    "regenerate: collector config --write <file> <generated-with arguments>",
                    err=True,
                )
                raise typer.Exit(1)
            return
        spec = collector_config.ConfigSpec(
            tuple(backend or ()),
            redact_content=not keep_content,
            mapping=mapping,
            tail_sampling=tail_sampling,
        )
    except collector_config.ConfigError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    if write is not None:
        changed = collector_config.write(write, spec)
        typer.echo(f"{write}: {'updated' if changed else 'already up to date'}", err=True)
        return
    typer.echo(collector_config.render(spec), nl=False)
