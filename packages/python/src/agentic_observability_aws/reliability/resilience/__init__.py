"""Offline chaos correlation and sampled resilience metrics (ADR-0010)."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import asdict, dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agentic_observability_aws.core.model import Span, TraceBatch
from agentic_observability_aws.observability.topology import reconstruct_trace

PREFIX = "agentic_observability_aws.experiment."
PHASES = ("baseline", "experiment", "recovery")
Token = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$", strict=True)]
Nano = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,19}$", strict=True)]


class Window(BaseModel):
    """Half-open request-start window, with requests fully contained before its end."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    start_unix_nano: Nano
    end_unix_nano: Nano

    @model_validator(mode="after")
    def ordered(self) -> Window:
        if not 0 < int(self.start_unix_nano) < int(self.end_unix_nano) <= 2**64 - 1:
            raise ValueError("window must have increasing positive uint64 nanoseconds")
        return self


ExperimentTool = Literal["mock", "aws-fis", "chaos-toolkit", "other"]
ExperimentFault = Literal[
    "latency",
    "timeout",
    "throttling",
    "tool_error",
    "unavailable",
    "retrieval_empty",
    "guardrail_blocked",
    "other",
]


class ExperimentLabels(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["1.0"]
    id: Token
    tool: ExperimentTool
    fault: ExperimentFault


class ExperimentAttributes(ExperimentLabels):
    """JSON Schema for the toolkit attribute subset on correlated spans."""

    model_config = ConfigDict(extra="forbid", frozen=True, alias_generator=lambda k: PREFIX + k)
    phase: Literal["baseline", "experiment", "recovery"]


class Experiment(ExperimentLabels):
    """Toolkit-owned metadata; never a FIS or OTel semantic-convention claim."""

    service_name: Token
    baseline: Window
    experiment: Window
    recovery: Window

    @model_validator(mode="after")
    def ordered(self) -> Experiment:
        if int(self.baseline.end_unix_nano) > int(self.experiment.start_unix_nano) or int(
            self.experiment.end_unix_nano
        ) > int(self.recovery.start_unix_nano):
            raise ValueError(
                "windows must be ordered baseline, experiment, recovery without overlap"
            )
        return self


@dataclass(frozen=True)
class ResilienceOptions:
    min_samples: int = 3
    recovery_consecutive: int = 3
    latency_tolerance_pct: float = 20.0
    failure_tolerance_pp: float = 0.0

    def __post_init__(self) -> None:
        for value in (self.min_samples, self.recovery_consecutive):
            if type(value) is not int or not 1 <= value <= 1_000_000:
                raise ValueError("sample thresholds must be integers from 1 to 1000000")
        for tolerance in (self.latency_tolerance_pct, self.failure_tolerance_pp):
            if (
                not isinstance(tolerance, (int, float))
                or isinstance(tolerance, bool)
                or not math.isfinite(tolerance)
                or not 0 <= tolerance <= 100
            ):
                raise ValueError("tolerances must be finite numbers from 0 to 100")


def _select(
    batch: TraceBatch, experiment: Experiment
) -> tuple[dict[str, list[Span]], Counter[str], list[tuple[list[Span], str]]]:
    groups: dict[str, list[Span]] = {phase: [] for phase in PHASES}
    excluded: Counter[str] = Counter()
    selected: list[tuple[list[Span], str]] = []
    for spans in batch.traces().values():
        roots = [s for s in spans if s.is_root]
        if len(roots) != 1:
            excluded["root_count"] += 1
            continue
        root = roots[0]
        if root.resource.attributes.get("service.name") != experiment.service_name:
            excluded["service_mismatch"] += 1
            continue
        graph = reconstruct_trace(spans)
        if (
            not graph["structure_valid"]
            or graph["missing_parent_span_ids"]
            or graph["outside_parent_span_ids"]
            or any(
                re.fullmatch(r"[0-9a-f]{32}", s.trace_id) is None
                or s.trace_id == "0" * 32
                or re.fullmatch(r"[0-9a-f]{16}", s.span_id) is None
                or s.span_id == "0" * 16
                for s in spans
            )
            or any(
                type(s.start_time_unix_nano) is not int
                or type(s.end_time_unix_nano) is not int
                or not 0 < s.start_time_unix_nano <= s.end_time_unix_nano <= 2**64 - 1
                for s in spans
            )
        ):
            excluded["invalid_trace"] += 1
            continue
        phase = next(
            (
                p
                for p in PHASES
                if int(getattr(experiment, p).start_unix_nano)
                <= root.start_time_unix_nano
                < int(getattr(experiment, p).end_unix_nano)
                and root.end_time_unix_nano <= int(getattr(experiment, p).end_unix_nano)
            ),
            None,
        )
        if phase is None:
            excluded["outside_windows"] += 1
            continue
        expected = {
            "id": experiment.id,
            "tool": experiment.tool,
            "fault": experiment.fault,
            "phase": phase,
            "schema_version": "1.0",
        }
        if any(
            PREFIX + key in s.attributes and s.attributes[PREFIX + key] != value
            for s in spans
            for key, value in expected.items()
        ):
            excluded["annotation_conflict"] += 1
            continue
        groups[phase].append(root)
        selected.append((spans, phase))
    return groups, excluded, selected


def annotate_experiment(batch: TraceBatch, experiment: Experiment) -> dict[str, Any]:
    """Explicitly annotate eligible complete traces. Conflicting annotations are never overwritten.

    Only toolkit metadata is added. Run the normal pipeline before exporting payloads.
    """
    _, excluded, selected = _select(batch, experiment)
    for spans, phase in selected:
        for span in spans:
            span.attributes.update(
                {
                    PREFIX + "schema_version": "1.0",
                    PREFIX + "id": experiment.id,
                    PREFIX + "tool": experiment.tool,
                    PREFIX + "fault": experiment.fault,
                    PREFIX + "phase": phase,
                }
            )
    return {"annotated_traces": len(selected), "excluded_traces": dict(sorted(excluded.items()))}


def _summary(roots: list[Span]) -> dict[str, Any]:
    durations = sorted((s.end_time_unix_nano - s.start_time_unix_nano) / 1e6 for s in roots)
    succeeded = sum(s.status.code == "STATUS_CODE_OK" for s in roots)
    failed = sum(s.status.code == "STATUS_CODE_ERROR" for s in roots)
    known = succeeded + failed
    return {
        "requests": len(roots),
        "succeeded": succeeded,
        "failed": failed,
        "unknown": len(roots) - known,
        "failure_rate": failed / known if known else None,
        "latency_p50_ms": durations[math.ceil(len(roots) * 0.5) - 1] if roots else None,
        "latency_p95_ms": durations[math.ceil(len(roots) * 0.95) - 1] if roots else None,
    }


def compare_experiment(
    batch: TraceBatch, experiment: Experiment, options: ResilienceOptions | None = None
) -> dict[str, Any]:
    """Compare complete request roots in explicit windows, without mutating or reading payloads.

    UNSET is unknown, not success. Recovery requires a trailing run of explicit successful
    requests within the baseline p95 latency tolerance. These are sampled observations, not SLOs.
    """
    opts = options or ResilienceOptions()
    groups, excluded, _ = _select(batch, experiment)
    summaries = {p: _summary(groups[p]) for p in PHASES}
    baseline, fault = summaries["baseline"], summaries["experiment"]
    ready = all(s["requests"] >= opts.min_samples and s["unknown"] == 0 for s in (baseline, fault))
    latency_pct = None
    failure_pp = None
    degraded = None
    if ready:
        b, f = baseline["latency_p95_ms"], fault["latency_p95_ms"]
        latency_pct = (f / b - 1) * 100 if b else (0.0 if f == 0 else None)
        failure_pp = (fault["failure_rate"] - baseline["failure_rate"]) * 100
        degraded = bool(
            f > b * (1 + opts.latency_tolerance_pct / 100) or failure_pp > opts.failure_tolerance_pp
        )
    recovery_status = "insufficient_data"
    recovery_time_ms = None
    stable_samples = 0
    if ready:
        recovery_status = "not_observed" if degraded else "not_needed"
        if degraded:
            ordered = sorted(
                groups["recovery"],
                key=lambda s: (s.end_time_unix_nano, s.start_time_unix_nano, s.trace_id, s.span_id),
            )
            run: list[Span] = []
            limit = baseline["latency_p95_ms"] * (1 + opts.latency_tolerance_pct / 100)
            # Equal completion timestamps form one observation: a failure resets the entire group.
            by_end: dict[int, list[Span]] = {}
            for s in ordered:
                by_end.setdefault(s.end_time_unix_nano, []).append(s)
            for same_end in by_end.values():
                if all(
                    s.status.code == "STATUS_CODE_OK"
                    and (s.end_time_unix_nano - s.start_time_unix_nano) / 1e6 <= limit
                    for s in same_end
                ):
                    run.extend(same_end)
                else:
                    run = []
            stable_samples = len(run)
            if stable_samples >= opts.recovery_consecutive:
                recovery_status = "recovered"
                recovery_time_ms = (
                    run[0].end_time_unix_nano - int(experiment.experiment.end_unix_nano)
                ) / 1e6
            elif len(ordered) < opts.recovery_consecutive:
                recovery_status = "insufficient_data"
    return {
        "schema_version": "1.0",
        "experiment": {"id": experiment.id, "tool": experiment.tool, "fault": experiment.fault},
        "options": asdict(opts),
        "phases": summaries,
        "excluded_traces": dict(sorted(excluded.items())),
        "comparison": {
            "status": "compared" if ready else "insufficient_data",
            "latency_p95_change_pct": latency_pct,
            "failure_rate_change_pp": failure_pp,
            "degraded": degraded,
        },
        "recovery": {
            "status": recovery_status,
            "time_to_recovery_ms": recovery_time_ms,
            "stable_samples": stable_samples,
        },
    }
