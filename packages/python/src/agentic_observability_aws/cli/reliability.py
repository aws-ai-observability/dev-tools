"""Offline reliability gates and generated Application Signals requests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
import yaml

from agentic_observability_aws.cli.telemetry import _load
from agentic_observability_aws.reliability.slo import (
    ReliabilityConfig,
    application_signals_slo,
    evaluate_gate,
    sli_counters,
)

app = typer.Typer(help="SLI counters, offline CI gates and Application Signals SLO generation.")


def _config(path: Path) -> ReliabilityConfig:
    try:
        return ReliabilityConfig.model_validate(yaml.safe_load(path.read_text()))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        typer.echo("Invalid reliability configuration; see the reliability guide.", err=True)
        raise typer.Exit(2) from exc


def _report(paths: list[Path], config: Path, gate: bool) -> None:
    cfg = _config(config)
    try:
        result = (evaluate_gate if gate else sli_counters)(_load(paths), cfg)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from exc
    typer.echo(json.dumps(result, indent=2))
    if gate and result["status"] != "pass":
        raise typer.Exit(1)


@app.command("counters")
def counters(
    paths: Annotated[list[Path], typer.Argument()],
    config: Annotated[Path, typer.Option("--config")],
) -> None:
    """Print scoped content-free good/total/unknown counter increments."""
    _report(paths, config, False)


@app.command("gate")
def gate(
    paths: Annotated[list[Path], typer.Argument()],
    config: Annotated[Path, typer.Option("--config")],
) -> None:
    """Exit 1 for failed/insufficient evidence; exit 2 for invalid input."""
    _report(paths, config, True)


@app.command("slo")
def slo(config: Annotated[Path, typer.Option("--config")]) -> None:
    """Print a CreateServiceLevelObjective JSON request; does not create resources."""
    typer.echo(json.dumps(application_signals_slo(_config(config)), indent=2))
