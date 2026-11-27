"""Findings reported by the validator, the rule engine and the Weaver bridge."""

from __future__ import annotations

import enum
from dataclasses import asdict, dataclass, field
from typing import Any

TOOL_SOURCE = "agentic-observability-aws"


class Severity(str, enum.Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"

    @property
    def rank(self) -> int:
        return {"error": 2, "warning": 1, "info": 0}[self.value]


@dataclass(frozen=True)
class Finding:
    """One problem found in telemetry.

    ``context`` holds structured details. It never contains a value that matched a secret or PII
    detector (ADR-0004): those findings name the detector and the location only.
    """

    code: str
    severity: Severity
    message: str
    check: str
    source: str = TOOL_SOURCE
    trace_id: str = ""
    span_id: str = ""
    span_name: str = ""
    context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["severity"] = self.severity.value
        return {k: v for k, v in d.items() if v not in ("", {}, None)}


def sort_findings(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: (-f.severity.rank, f.code, f.trace_id, f.span_id))


def summarize(findings: list[Finding]) -> dict[str, int]:
    out = {s.value: 0 for s in Severity}
    for f in findings:
        out[f.severity.value] += 1
    return out
