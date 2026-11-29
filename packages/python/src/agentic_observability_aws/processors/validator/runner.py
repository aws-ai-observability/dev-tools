"""Run the validation checks for a profile and collect findings (backlog V-04 to V-07)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from agentic_observability_aws.core.findings import Finding, sort_findings
from agentic_observability_aws.core.model import TraceBatch
from agentic_observability_aws.processors.validator import (
    agentcore,
    content,
    cross_span,
    omni,
    weaver,
)

PROFILES = ("core", "omni")


@dataclass
class ValidationOptions:
    profile: str = "core"
    """``core``: cross-span, source-specific, content and AgentCore checks (the AgentCore checks run
    only on AgentCore telemetry). ``omni`` adds ADR-0005 limits."""
    conformance: bool = False
    """Also run Weaver live-check (ADR-0007)."""
    weaver: weaver.WeaverOptions = field(default_factory=weaver.WeaverOptions)
    now_ns: int | None = None
    """Reference time for the omni timestamp window. Defaults to the current time."""
    env: Mapping[str, str] | None = None
    """Environment for the omni protocol check. Defaults to ``os.environ``."""
    repeated_tool_threshold: int = 3


def validate(batch: TraceBatch, options: ValidationOptions | None = None) -> list[Finding]:
    opts = options or ValidationOptions()
    if opts.profile not in PROFILES:
        raise ValueError(f"unknown profile {opts.profile!r}; choose one of {', '.join(PROFILES)}")
    findings = cross_span.run(batch, repeated_tool_threshold=opts.repeated_tool_threshold)
    findings += content.run(batch)
    findings += agentcore.run(batch)
    if opts.profile == "omni":
        findings += omni.run(batch, now_ns=opts.now_ns, env=opts.env)
    if opts.conformance:
        findings += weaver.run(batch, opts.weaver)
    return sort_findings(findings)
