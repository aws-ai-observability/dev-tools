"""``doctor`` and ``doctor omni`` (backlog V-13). Read-only."""

from __future__ import annotations

import json
import os
from typing import Annotated

import typer

from agentic_observability_aws.diagnostics import doctor

app = typer.Typer(help="Read-only environment checks.", invoke_without_command=True)

_ICON = {"ok": "ok  ", "warn": "WARN", "fail": "FAIL", "info": "info", "skip": "skip"}


def _print(checks: list[doctor.Check], as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps([c.to_dict() for c in checks], indent=2))
        return
    for c in checks:
        typer.echo(f"[{_ICON.get(c.status, c.status)}] {c.name}: {c.detail}")


@app.callback()
def main(
    ctx: typer.Context,
    as_json: Annotated[bool, typer.Option("--json", help="JSON output.")] = False,
) -> None:
    """Provider, Bedrock hooks, exporter, content capture, credentials, AgentCore settings."""
    if ctx.invoked_subcommand is not None:
        return
    checks = doctor.run(os.environ)
    _print(checks, as_json)
    if doctor.worst(checks) == doctor.FAIL:
        raise typer.Exit(1)


@app.command("omni")
def omni(
    offline: Annotated[
        bool, typer.Option(help="Skip the TLS probe and the X-Ray API call.")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help="JSON output.")] = False,
) -> None:
    """CloudWatch OTLP endpoint, SigV4 credentials, protocol, Transaction Search status."""
    checks = doctor.check_omni(os.environ, offline=offline)
    _print(checks, as_json)
    if doctor.worst(checks) == doctor.FAIL:
        raise typer.Exit(1)


@app.command("agentcore")
def agentcore(
    as_json: Annotated[bool, typer.Option("--json", help="JSON output.")] = False,
) -> None:
    """AgentCore Observability settings: ADOT distro, log group, service name. No AWS calls."""
    checks = doctor.check_agentcore(os.environ)
    _print(checks, as_json)
    if doctor.worst(checks) == doctor.FAIL:
        raise typer.Exit(1)
