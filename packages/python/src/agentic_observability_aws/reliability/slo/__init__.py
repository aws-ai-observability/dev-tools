"""Explicit outcome counters, offline gates and Application Signals request definitions.

Toolkit attributes are private extensions, not OpenTelemetry semantic conventions.
Counting is stateless per batch; supply complete, unsampled executions exactly once.
"""

from __future__ import annotations

from typing import Any, Literal

from opentelemetry.metrics import Meter
from pydantic import BaseModel, ConfigDict, Field, model_validator

from agentic_observability_aws.core.model import TraceBatch

TASK_OUTCOME = "aoa.task.success"
TOOL_OUTCOME = "aoa.tool.success"


class ReliabilityConfig(BaseModel):
    """One explicitly scoped SLI and request-based SLO; rejects unknown config keys."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    name: str = Field(
        min_length=2, max_length=128, pattern=r"^[A-Za-z0-9][-._ A-Za-z0-9]*[A-Za-z0-9]$"
    )
    sli: Literal["agent.task.success_rate", "agent.tool.success_rate", "agent.execution.duration"]
    service_name: str = Field(min_length=1, max_length=128)
    agent_name: str = Field(min_length=1, max_length=128)
    environment: str = Field(min_length=1, max_length=128)
    namespace: str = Field(default="AgenticObservability", min_length=1, max_length=255)
    target: float = Field(default=0.99, gt=0, le=1)
    window_days: int = Field(default=30, ge=1, le=30)
    period_seconds: int = Field(default=60, ge=60, le=3600, multiple_of=60)
    threshold_ms: int | None = Field(default=None, gt=0, le=1_000_000_000)
    min_samples: int = Field(default=20, ge=1)
    burn_rate_windows_minutes: list[int] = Field(default_factory=lambda: [60], max_length=10)

    @model_validator(mode="after")
    def check_threshold(self) -> ReliabilityConfig:
        if (self.sli == "agent.execution.duration") != (self.threshold_ms is not None):
            raise ValueError("threshold_ms is required only for agent.execution.duration")
        windows = self.burn_rate_windows_minutes
        if len(windows) != len(set(windows)) or any(
            type(w) is not int or w < 1 or w > min(10080, self.window_days * 1440) for w in windows
        ):
            raise ValueError("burn windows must be unique positive minutes within the SLO interval")
        if self.namespace.startswith(":"):
            raise ValueError("CloudWatch namespaces cannot start with ':'")
        return self

    @property
    def dimensions(self) -> dict[str, str]:
        return {
            "service.name": self.service_name,
            "gen_ai.agent.name": self.agent_name,
            "deployment.environment.name": self.environment,
        }

    @property
    def metric_prefix(self) -> str:
        if self.sli == "agent.execution.duration":
            # The threshold is part of the series identity: different latency SLOs cannot mix.
            return f"agent.execution.duration.le_{self.threshold_ms}ms"
        return self.sli.removesuffix(".success_rate")


def sli_counters(batch: TraceBatch, config: ReliabilityConfig) -> dict[str, Any]:
    """Count explicit outcomes on completed task roots or execute_tool spans.

    Duplicates are input errors, including conflicting copies. Missing outcomes and malformed
    durations are unknown, never silently good. Scope mismatches are excluded before counting.
    """
    good = total = unknown = 0
    seen: set[tuple[str, str]] = set()
    for span in batch.spans():
        identity = (span.trace_id, span.span_id)
        if identity in seen:
            raise ValueError("duplicate span identity")
        seen.add(identity)
        dims = config.dimensions
        if any(
            (span.attributes if key == "gen_ai.agent.name" else span.resource.attributes).get(key)
            != value
            for key, value in dims.items()
        ):
            continue
        tool = config.sli == "agent.tool.success_rate"
        if (tool and span.operation != "execute_tool") or (not tool and not span.is_root):
            continue
        total += 1
        outcome: Any
        if span.start_time_unix_nano <= 0 or span.end_time_unix_nano < span.start_time_unix_nano:
            unknown += 1
            continue
        if config.sli == "agent.execution.duration":
            duration_ms = (span.end_time_unix_nano - span.start_time_unix_nano) / 1_000_000
            outcome = duration_ms <= (config.threshold_ms or 0)
        else:
            outcome = span.attributes.get(TOOL_OUTCOME if tool else TASK_OUTCOME)
        if type(outcome) is not bool:
            unknown += 1
            continue
        good += int(outcome)
    return {
        "schema_version": "1.0",
        "sli": config.sli,
        "metric_prefix": config.metric_prefix,
        "dimensions": config.dimensions,
        "good": good,
        "total": total,
        "unknown": unknown,
    }


def evaluate_gate(batch: TraceBatch, config: ReliabilityConfig) -> dict[str, Any]:
    """Fixture-only gate. Unknown outcomes or too few samples fail closed."""
    counts = sli_counters(batch, config)
    total, good = counts["total"], counts["good"]
    rate = good / total if total else None
    sufficient = total >= config.min_samples and counts["unknown"] == 0
    status = (
        "insufficient_data"
        if not sufficient
        else ("pass" if rate is not None and rate >= config.target else "fail")
    )
    return {
        **counts,
        "status": status,
        "success_rate": rate,
        "target": config.target,
        "min_samples": config.min_samples,
        "allowed_bad_requests": total * (1 - config.target),
        "observed_bad_requests": total - good,
    }


def emit_sli_counters(batch: TraceBatch, config: ReliabilityConfig, meter: Meter) -> dict[str, Any]:
    """Emit OTel monotonic delta increments; use before sampling, once per execution.

    The caller owns MeterProvider/export and cumulative-to-delta conversion for CloudWatch Sum.
    No trace IDs, outcome content, session IDs or model names become dimensions.
    """
    counts = sli_counters(batch, config)
    for suffix in ("good", "total", "unknown"):
        meter.create_counter(f"{config.metric_prefix}.{suffix}", unit="{request}").add(
            counts[suffix], config.dimensions
        )
    return counts


def application_signals_slo(config: ReliabilityConfig) -> dict[str, Any]:
    """Generate a CreateServiceLevelObjective request body; never calls AWS."""

    def query(suffix: str) -> list[dict[str, Any]]:
        return [
            {
                "Id": suffix,
                "MetricStat": {
                    "Metric": {
                        "Namespace": config.namespace,
                        "MetricName": f"{config.metric_prefix}.{suffix}",
                        "Dimensions": [
                            {"Name": k, "Value": v} for k, v in config.dimensions.items()
                        ],
                    },
                    "Period": config.period_seconds,
                    "Stat": "Sum",
                },
                "ReturnData": True,
            }
        ]

    return {
        "Name": config.name,
        "RequestBasedSliConfig": {
            "RequestBasedSliMetricConfig": {
                "TotalRequestCountMetric": query("total"),
                "MonitoredRequestCountMetric": {"GoodCountMetric": query("good")},
            },
        },
        "Goal": {
            "AttainmentGoal": config.target * 100,
            "Interval": {
                "RollingInterval": {"Duration": config.window_days, "DurationUnit": "DAY"}
            },
        },
        "BurnRateConfigurations": [
            {"LookBackWindowMinutes": minutes} for minutes in config.burn_rate_windows_minutes
        ],
    }
