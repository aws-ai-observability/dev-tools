"""Generate Collector configs that route agent telemetry to one or more backends (backlog E-02).

Every generated config runs the same processors in front of the backends:

    memory_limiter → transform/genai → filter/content_events → transform/redact → batch

``transform/genai`` is generated from the mapping file (V-12) and the redaction processors from the
default redaction policy (E-03, ADR-0004). One traces pipeline fans out to every backend's
exporters; each exporter keeps its own queue and retries, so a slow backend does not hold up the
others.

Backends: ``cloudwatch`` (X-Ray and CloudWatch Logs OTLP endpoints with SigV4, ADR-0005),
``langfuse``, ``datadog`` (Datadog exporter and connector), ``tempo`` and ``jaeger``. Endpoints and
keys come from environment variables, listed in each config's header.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from agentic_observability_aws.core.specs import DEFAULT_MAPPING
from agentic_observability_aws.integrations.collector import ottl, redaction

HEADER_PREFIX = "# generated-with: "


@dataclass(frozen=True)
class Backend:
    name: str
    title: str
    env: dict[str, str]
    """Environment variable → what it holds. Variables with a ``:-`` default are optional."""
    exporters: dict[str, Any]
    trace_exporters: tuple[str, ...]
    extensions: dict[str, Any] = field(default_factory=dict)
    connectors: dict[str, Any] = field(default_factory=dict)
    pipelines: dict[str, Any] = field(default_factory=dict)
    """Pipelines besides the shared traces pipeline (CloudWatch logs, Datadog trace metrics)."""
    docs: str = ""


def _otlp_grpc(name: str, endpoint_var: str, insecure_var: str) -> dict[str, Any]:
    return {
        f"otlp/{name}": {
            "endpoint": f"${{env:{endpoint_var}}}",
            "tls": {"insecure": f"${{env:{insecure_var}:-false}}"},
        }
    }


BACKENDS: dict[str, Backend] = {
    b.name: b
    for b in (
        Backend(
            name="cloudwatch",
            title="Amazon CloudWatch (X-Ray traces, CloudWatch Logs; appears in CloudWatch Omni)",
            env={
                "AWS_REGION": "AWS Region of the X-Ray and CloudWatch Logs OTLP endpoints",
                "AGENTIC_OBSERVABILITY_AWS_LOG_GROUP": "CloudWatch Logs log group for OTLP logs",
            },
            extensions={
                "sigv4auth/xray": {"region": "${env:AWS_REGION}", "service": "xray"},
                "sigv4auth/logs": {"region": "${env:AWS_REGION}", "service": "logs"},
            },
            exporters={
                "otlphttp/cloudwatch_traces": {
                    "compression": "gzip",
                    "traces_endpoint": "https://xray.${env:AWS_REGION}.amazonaws.com/v1/traces",
                    "auth": {"authenticator": "sigv4auth/xray"},
                    "headers": {
                        "x-aws-log-group": "${env:AGENTIC_OBSERVABILITY_AWS_LOG_GROUP}",
                        "x-aws-log-stream": "default",
                    },
                },
                "otlphttp/cloudwatch_logs": {
                    "compression": "gzip",
                    "logs_endpoint": "https://logs.${env:AWS_REGION}.amazonaws.com/v1/logs",
                    "headers": {
                        "x-aws-log-group": "${env:AGENTIC_OBSERVABILITY_AWS_LOG_GROUP}",
                        "x-aws-log-stream": "default",
                    },
                    "auth": {"authenticator": "sigv4auth/logs"},
                },
            },
            trace_exporters=("otlphttp/cloudwatch_traces",),
            pipelines={
                "logs/cloudwatch": {
                    "receivers": ["otlp"],
                    "processors": ["memory_limiter", "batch"],
                    "exporters": ["otlphttp/cloudwatch_logs"],
                }
            },
            docs="https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-OTLPSimplesetup.html",
        ),
        Backend(
            name="langfuse",
            title="Langfuse (OTLP/HTTP, Basic auth)",
            env={
                "LANGFUSE_AUTH": "base64 of '<public key>:<secret key>'",
                "LANGFUSE_OTEL_ENDPOINT": (
                    "optional; default https://cloud.langfuse.com/api/public/otel (EU). "
                    "US: https://us.cloud.langfuse.com/api/public/otel"
                ),
            },
            exporters={
                "otlphttp/langfuse": {
                    "endpoint": "${env:LANGFUSE_OTEL_ENDPOINT:-https://cloud.langfuse.com/api/public/otel}",
                    "headers": {
                        "Authorization": "Basic ${env:LANGFUSE_AUTH}",
                        "x-langfuse-ingestion-version": "4",
                    },
                }
            },
            trace_exporters=("otlphttp/langfuse",),
            docs="https://langfuse.com/integrations/native/opentelemetry",
        ),
        Backend(
            name="datadog",
            title="Datadog (Datadog exporter, and the Datadog connector for trace metrics)",
            env={
                "DD_API_KEY": "Datadog API key",
                "DD_SITE": "optional; default datadoghq.com",
            },
            connectors={"datadog/connector": {}},
            exporters={
                "datadog": {
                    "api": {"key": "${env:DD_API_KEY}", "site": "${env:DD_SITE:-datadoghq.com}"}
                }
            },
            trace_exporters=("datadog/connector", "datadog"),
            pipelines={
                "metrics/datadog": {
                    "receivers": ["datadog/connector"],
                    "processors": ["batch"],
                    "exporters": ["datadog"],
                }
            },
            docs="https://docs.datadoghq.com/opentelemetry/setup/collector_exporter/datadog_exporter/",
        ),
        Backend(
            name="tempo",
            title="Grafana Tempo (OTLP/gRPC)",
            env={
                "TEMPO_OTLP_ENDPOINT": "Tempo OTLP gRPC endpoint, for example tempo:4317",
                "TEMPO_INSECURE": "optional; true for a plaintext endpoint (default false)",
            },
            exporters=_otlp_grpc("tempo", "TEMPO_OTLP_ENDPOINT", "TEMPO_INSECURE"),
            trace_exporters=("otlp/tempo",),
            docs="https://grafana.com/docs/tempo/latest/configuration/",
        ),
        Backend(
            name="jaeger",
            title="Jaeger v2 (OTLP/gRPC)",
            env={
                "JAEGER_OTLP_ENDPOINT": "Jaeger OTLP gRPC endpoint, for example jaeger:4317",
                "JAEGER_INSECURE": "optional; true for a plaintext endpoint (default false)",
            },
            exporters=_otlp_grpc("jaeger", "JAEGER_OTLP_ENDPOINT", "JAEGER_INSECURE"),
            trace_exporters=("otlp/jaeger",),
            docs="https://www.jaegertracing.io/docs/latest/apis/#opentelemetry-protocol",
        ),
    )
}


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class ConfigSpec:
    backends: tuple[str, ...]
    redact_content: bool = True
    mapping: str = DEFAULT_MAPPING
    tail_sampling: bool = False

    def __post_init__(self) -> None:
        if not self.backends:
            raise ConfigError("at least one backend is required")
        unknown = [b for b in self.backends if b not in BACKENDS]
        if unknown:
            raise ConfigError(
                f"unknown backends {unknown}; choose from {', '.join(sorted(BACKENDS))}"
            )
        if len(set(self.backends)) != len(self.backends):
            raise ConfigError("each backend may be named once")

    def args(self) -> list[str]:
        out: list[str] = []
        for b in self.backends:
            out += ["--backend", b]
        if not self.redact_content:
            out.append("--keep-content")
        if self.tail_sampling:
            out.append("--tail-sampling")
        if self.mapping != DEFAULT_MAPPING:
            out += ["--mapping", self.mapping]
        return out

    @classmethod
    def from_args(cls, args: list[str]) -> ConfigSpec:
        backends: list[str] = []
        redact = True
        mapping = DEFAULT_MAPPING
        tail_sampling = False
        it = iter(args)
        for a in it:
            if a == "--backend":
                backends.append(next(it, ""))
            elif a == "--keep-content":
                redact = False
            elif a == "--tail-sampling":
                tail_sampling = True
            elif a == "--mapping":
                mapping = next(it, DEFAULT_MAPPING)
            else:
                raise ConfigError(f"unrecognised argument in header: {a!r}")
        return cls(tuple(backends), redact, mapping, tail_sampling)


def _dump(section: dict[str, Any], indent: int = 2) -> list[str]:
    text = yaml.safe_dump(section, sort_keys=False, default_flow_style=False, width=1000)
    pad = " " * indent
    return [pad + line if line else line for line in text.rstrip("\n").split("\n")]


def _flow(items: list[str]) -> str:
    return "[" + ", ".join(items) + "]"


def render(spec: ConfigSpec) -> str:
    backends = [BACKENDS[b] for b in spec.backends]
    lines = [
        "# Reference Collector config: OTLP in; " + ", ".join(b.name for b in backends) + " out.",
        f"{HEADER_PREFIX}{shlex.join(spec.args())}",
        "# Generated by `agentic-observability-aws collector config`. Do not edit by hand:",
        "# regenerate with --write; CI runs --check.",
        "#",
        "# Backends:",
    ]
    for b in backends:
        lines.append(f"#   {b.name}: {b.title}")
        lines.append(f"#     {b.docs}")
    lines.append("# Environment:")
    for b in backends:
        for var, what in b.env.items():
            lines.append(f"#   {var}: {what}")
    if spec.redact_content:
        lines.append(
            "# Content (prompts, completions, tool arguments and results) is removed before export"
        )
        lines.append("# (ADR-0004). Generate with --keep-content to send it to the backends.")
    else:
        lines.append(
            "# --keep-content: prompts, completions and tool payloads reach every backend."
        )
    lines += [
        "",
        "receivers:",
        "  otlp:",
        "    protocols:",
        "      grpc:",
        "        endpoint: 0.0.0.0:4317",
        "      http:",
        "        endpoint: 0.0.0.0:4318",
        "",
        "processors:",
        "  memory_limiter:",
        "    check_interval: 1s",
        "    limit_percentage: 80",
        "    spike_limit_percentage: 20",
    ]
    lines += ottl.render_for(spec.mapping).rstrip("\n").split("\n")
    if spec.redact_content:
        lines += redaction.render().rstrip("\n").split("\n")
    if spec.tail_sampling:
        from agentic_observability_aws.integrations.collector.sampling import processor

        lines += _dump(processor())
    lines += [
        "  batch:",
        "    # Stay well under the CloudWatch limit of 10,000 spans per request.",
        "    send_batch_size: 1000",
        "    send_batch_max_size: 5000",
    ]
    extensions: dict[str, Any] = {}
    connectors: dict[str, Any] = {}
    exporters: dict[str, Any] = {}
    for b in backends:
        extensions.update(b.extensions)
        connectors.update(b.connectors)
        exporters.update(b.exporters)
    if extensions:
        lines += ["", "extensions:", *_dump(extensions)]
    if connectors:
        lines += ["", "connectors:", *_dump(connectors)]
    lines += ["", "exporters:", *_dump(exporters)]

    trace_processors = ["memory_limiter", ottl.PROCESSOR]
    if spec.redact_content:
        trace_processors += [redaction.FILTER, redaction.TRANSFORM]
    if spec.tail_sampling:
        trace_processors.append("tail_sampling/ai")
    trace_processors.append("batch")
    lines += ["", "service:"]
    if extensions:
        lines.append(f"  extensions: {_flow(list(extensions))}")
    lines += [
        "  pipelines:",
        "    traces:",
        "      receivers: [otlp]",
        f"      processors: {_flow(trace_processors)}",
        f"      exporters: {_flow([e for b in backends for e in b.trace_exporters])}",
    ]
    for b in backends:
        for name, p in b.pipelines.items():
            lines.append(f"    {name}:")
            for key in ("receivers", "processors", "exporters"):
                lines.append(f"      {key}: {_flow(p[key])}")
    return "\n".join(lines) + "\n"


_HEADER = re.compile(rf"^{re.escape(HEADER_PREFIX)}(.*)$", re.MULTILINE)


def spec_of(text: str) -> ConfigSpec:
    """The spec recorded in a generated config's ``# generated-with:`` header."""
    m = _HEADER.search(text)
    if m is None:
        raise ConfigError(f"no '{HEADER_PREFIX.strip()}' header: not a generated config")
    return ConfigSpec.from_args(shlex.split(m.group(1)))


def write(path: Path, spec: ConfigSpec) -> bool:
    """Write the config. Returns True when the file changed."""
    text = render(spec)
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    path.write_text(text, encoding="utf-8")
    return True


def is_current(path: Path) -> bool:
    text = path.read_text(encoding="utf-8")
    return render(spec_of(text)) == text
