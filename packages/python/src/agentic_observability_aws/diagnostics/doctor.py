"""Read-only environment diagnostics (backlog V-13, ADR-0002, ADR-0005).

Nothing here changes configuration, sends telemetry, or prints credential values. ``doctor omni``
makes two read-only network calls unless ``offline=True``: a TLS handshake with the regional
CloudWatch OTLP traces host, and X-Ray ``GetTraceSegmentDestination`` (Transaction Search status).

Provider checks inspect the *current process*. From the CLI they show what a fresh process sees;
call :func:`run` inside the application (after its telemetry setup) for the real answer.
"""

from __future__ import annotations

import os
import socket
import ssl
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from typing import Any
from urllib.parse import urlparse

OK, WARN, FAIL, INFO, SKIP = "ok", "warn", "fail", "info", "skip"
TRUTHY = {"1", "true", "yes", "on"}
CONTENT_CAPTURE_FLAGS = (
    "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT",
    "TRACELOOP_TRACE_CONTENT",
)


@dataclass
class Check:
    name: str
    status: str
    detail: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"name": self.name, "status": self.status, "detail": self.detail}
        if self.data:
            d["data"] = self.data
        return d


def _pkg(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def _qualname(obj: object) -> str:
    return f"{type(obj).__module__}.{type(obj).__qualname__}"


# --- provider -------------------------------------------------------------------------------


def check_provider(env: Mapping[str, str], provider: Any = None) -> list[Check]:
    from opentelemetry import trace as trace_api
    from opentelemetry.sdk.trace import TracerProvider

    from agentic_observability_aws.exporters.reconciling import ReconcilingSpanExporter

    provider = provider if provider is not None else trace_api.get_tracer_provider()
    out: list[Check] = []
    adot = _pkg("aws-opentelemetry-distro")
    hints = []
    if adot:
        hints.append(f"aws-opentelemetry-distro {adot} installed")
    if env.get("OTEL_PYTHON_DISTRO"):
        hints.append(f"OTEL_PYTHON_DISTRO={env['OTEL_PYTHON_DISTRO']}")
    if env.get("DISABLE_ADOT_OBSERVABILITY", "").lower() in TRUTHY:
        hints.append("DISABLE_ADOT_OBSERVABILITY=true")
    if not isinstance(provider, TracerProvider):
        out.append(
            Check(
                "tracer provider",
                INFO,
                f"no SDK TracerProvider in this process ({_qualname(provider)}); "
                "run doctor inside the application to inspect its provider",
                {"hints": hints},
            )
        )
        return out
    processors = getattr(getattr(provider, "_active_span_processor", None), "_span_processors", ())
    rows = []
    unprocessed = []
    for p in processors:
        holder = getattr(p, "_batch_processor", p)
        exporter = getattr(holder, "_exporter", None) or getattr(p, "span_exporter", None)
        wrapped = isinstance(exporter, ReconcilingSpanExporter)
        inner = exporter.exporter if isinstance(exporter, ReconcilingSpanExporter) else exporter
        rows.append(
            {
                "processor": _qualname(p),
                "exporter": _qualname(inner) if inner is not None else None,
                "reconciled": wrapped,
            }
        )
        if not wrapped:
            unprocessed.append(_qualname(p))
    owner = "ADOT" if _qualname(provider).startswith("amazon.") or adot else "application"
    out.append(
        Check(
            "tracer provider",
            OK,
            f"{_qualname(provider)} (likely installed by {owner}) with {len(rows)} processor(s)",
            {"processors": rows, "hints": hints},
        )
    )
    if rows:
        out.append(
            Check(
                "toolkit attached",
                OK if not unprocessed else WARN,
                "every processor's exporter is wrapped"
                if not unprocessed
                else f"not processed by the toolkit: {', '.join(unprocessed)} "
                "(call agentic_observability_aws.configure() after telemetry setup)",
            )
        )
    return out


# --- exporter endpoint and protocol ----------------------------------------------------------


def _is_cloudwatch(host: str) -> bool:
    return host.startswith(("xray.", "logs.")) and host.endswith(
        (".amazonaws.com", ".amazonaws.com.cn")
    )


def check_exporter(env: Mapping[str, str]) -> list[Check]:
    endpoint = env.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT") or env.get(
        "OTEL_EXPORTER_OTLP_ENDPOINT"
    )
    protocol = (
        env.get("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL")
        or env.get("OTEL_EXPORTER_OTLP_PROTOCOL")
        or ""
    ).strip()
    out: list[Check] = []
    if not endpoint:
        out.append(
            Check(
                "exporter endpoint",
                INFO,
                "OTEL_EXPORTER_OTLP_(TRACES_)ENDPOINT not set; exporters use their defaults "
                "(localhost:4317 gRPC / localhost:4318 HTTP)",
            )
        )
    else:
        host = urlparse(endpoint if "://" in endpoint else f"//{endpoint}").hostname or ""
        kind = (
            "CloudWatch OTLP"
            if _is_cloudwatch(host)
            else (
                "local Collector" if host in ("localhost", "127.0.0.1", "0.0.0.0") else "remote"  # noqa: S104
            )
        )
        out.append(
            Check("exporter endpoint", OK, f"{endpoint} ({kind})", {"host": host, "kind": kind})
        )
        if kind == "CloudWatch OTLP":
            if protocol == "grpc":
                out.append(
                    Check(
                        "exporter protocol",
                        FAIL,
                        "grpc: CloudWatch OTLP endpoints accept HTTP only",
                    )
                )
            path = urlparse(endpoint).path
            if env.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT") and path.rstrip("/") != "/v1/traces":
                out.append(
                    Check(
                        "exporter path",
                        WARN,
                        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT is used as-is: "
                        "it should end in /v1/traces",
                    )
                )
    if protocol and not any(c.name == "exporter protocol" for c in out):
        out.append(Check("exporter protocol", OK, protocol))
    return out


# --- content capture -------------------------------------------------------------------------


def check_content_capture(env: Mapping[str, str]) -> list[Check]:
    enabled = [f for f in CONTENT_CAPTURE_FLAGS if env.get(f, "").lower() in TRUTHY]
    out = [
        Check(
            "content capture flags",
            WARN if enabled else OK,
            f"enabled: {', '.join(enabled)} (message content is recorded)"
            if enabled
            else "no upstream content-capture flag is enabled",
        ),
        Check(
            "strands content",
            INFO,
            "Strands records prompts, completions and tool I/O with no opt-in; keep redaction on "
            "(configure() default) or redact in the Collector",
        ),
    ]
    if env.get("AWS_REDACT_SPAN_ATTRIBUTES"):
        out.append(
            Check(
                "ADOT attribute redaction",
                OK,
                "AWS_REDACT_SPAN_ATTRIBUTES is set (attribute names only; events and stack traces "
                "still need the toolkit redactor)",
            )
        )
    return out


# --- credentials -----------------------------------------------------------------------------


def _session(env: Mapping[str, str]) -> Any:
    import botocore.session

    return botocore.session.get_session()


def check_credentials(
    env: Mapping[str, str], session_factory: Callable[[Mapping[str, str]], Any] = _session
) -> list[Check]:
    try:
        session = session_factory(env)
    except ImportError:
        return [Check("AWS credentials", SKIP, "botocore not installed (pip install boto3)")]
    try:
        creds = session.get_credentials()
    except Exception as e:  # botocore raises many types for broken config
        return [Check("AWS credentials", FAIL, f"credential resolution failed: {type(e).__name__}")]
    region = (
        session.get_config_variable("region") if hasattr(session, "get_config_variable") else None
    )
    out = [
        Check(
            "AWS credentials",
            OK if creds else FAIL,
            f"resolved via {getattr(creds, 'method', 'unknown')}"
            if creds
            else "no credentials found",
            {"method": getattr(creds, "method", None)} if creds else {},
        ),
        Check(
            "AWS region", OK if region else WARN, region or "no region configured (set AWS_REGION)"
        ),
    ]
    return out


# --- omni ------------------------------------------------------------------------------------


def _tls_probe(host: str, timeout: float = 5.0) -> None:
    ctx = ssl.create_default_context()
    with socket.create_connection((host, 443), timeout=timeout) as sock:
        with ctx.wrap_socket(sock, server_hostname=host):
            pass


def _transaction_search(session: Any, region: str) -> dict[str, Any]:
    client = session.create_client("xray", region_name=region)
    resp: dict[str, Any] = client.get_trace_segment_destination()
    return resp


def check_omni(
    env: Mapping[str, str],
    *,
    offline: bool = False,
    session_factory: Callable[[Mapping[str, str]], Any] = _session,
    probe: Callable[[str], None] = _tls_probe,
    transaction_search: Callable[[Any, str], dict[str, Any]] = _transaction_search,
) -> list[Check]:
    out = check_exporter(env)
    try:
        session = session_factory(env)
    except ImportError:
        return [*out, Check("omni", SKIP, "botocore not installed (pip install boto3)")]
    region = (
        env.get("AWS_REGION")
        or env.get("AWS_DEFAULT_REGION")
        or session.get_config_variable("region")
    )
    if not region:
        return [*out, Check("AWS region", FAIL, "no region configured (set AWS_REGION)")]
    host = f"xray.{region}.amazonaws.com"
    out.append(
        Check("CloudWatch OTLP traces endpoint", INFO, f"https://{host}/v1/traces (HTTP only)")
    )
    out += check_credentials(env, lambda _env: session)
    if offline:
        out.append(Check("endpoint reachability", SKIP, "offline"))
        out.append(Check("Transaction Search", SKIP, "offline"))
        return out
    try:
        probe(host)
        out.append(Check("endpoint reachability", OK, f"TLS handshake with {host}:443 succeeded"))
    except OSError as e:
        out.append(Check("endpoint reachability", FAIL, f"{host}:443: {type(e).__name__}: {e}"))
    try:
        resp = transaction_search(session, region)
        dest, status = resp.get("Destination"), resp.get("Status")
        good = dest == "CloudWatchLogs" and status == "ACTIVE"
        out.append(
            Check(
                "Transaction Search",
                OK if good else FAIL,
                f"segment destination {dest}, status {status}"
                + ("" if good else ": enable Transaction Search so spans reach CloudWatch / Omni"),
            )
        )
    except Exception as e:
        out.append(Check("Transaction Search", WARN, f"could not read status: {type(e).__name__}"))
    return out


# --- entry points ----------------------------------------------------------------------------


# --- Bedrock hooks (B-01 to B-03) ----------------------------------------------------------


def check_bedrock(instrumentor: Any = None) -> list[Check]:
    """Is botocore instrumented, and are the toolkit's Bedrock hooks chained onto it?"""
    from agentic_observability_aws.integrations.bedrock import hooks

    if instrumentor is None:
        try:
            from opentelemetry.instrumentation.botocore import BotocoreInstrumentor
        except ImportError:
            return [
                Check(
                    "Bedrock hooks",
                    SKIP,
                    "opentelemetry-instrumentation-botocore is not installed (extra 'bedrock')",
                )
            ]
        instrumentor = BotocoreInstrumentor()  # type: ignore[no-untyped-call]
    if not getattr(instrumentor, "is_instrumented_by_opentelemetry", False):
        return [
            Check(
                "Bedrock hooks",
                INFO,
                "botocore is not instrumented in this process; run doctor inside the application",
            )
        ]
    ours = hooks._is_ours(getattr(instrumentor, "request_hook", None))
    return [
        Check(
            "Bedrock hooks",
            OK if ours else WARN,
            "ApplyGuardrail, Retrieve, RetrieveAndGenerate and guardrail metadata are recorded"
            if ours
            else "botocore is instrumented without the toolkit's Bedrock hooks "
            "(call agentic_observability_aws.configure())",
        )
    ]


# --- AgentCore (A-01) -----------------------------------------------------------------------


def _resource_attributes(env: Mapping[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in env.get("OTEL_RESOURCE_ATTRIBUTES", "").split(","):
        key, sep, value = part.partition("=")
        if sep and key.strip():
            out[key.strip()] = value.strip()
    return out


def check_agentcore(env: Mapping[str, str]) -> list[Check]:
    """Settings AgentCore Observability needs, from the environment only (no AWS calls)."""
    res = _resource_attributes(env)
    log_groups = res.get("aws.log.group.names", "")
    observability = env.get("AGENT_OBSERVABILITY_ENABLED", "").lower() in TRUTHY
    in_runtime = res.get("cloud.platform") == "aws_bedrock_agentcore"
    if not (observability or in_runtime or "/aws/bedrock-agentcore/" in log_groups):
        return [Check("AgentCore", SKIP, "no AgentCore Observability settings in the environment")]
    out: list[Check] = []
    if env.get("DISABLE_ADOT_OBSERVABILITY", "").lower() in TRUTHY:
        out.append(
            Check(
                "AgentCore ADOT",
                INFO,
                "DISABLE_ADOT_OBSERVABILITY=true: AgentCore Runtime adds no OTel settings; "
                "the agent's telemetry configuration is entirely your own",
            )
        )
        return out
    distro = env.get("OTEL_PYTHON_DISTRO", "")
    configurator = env.get("OTEL_PYTHON_CONFIGURATOR", "")
    out.append(
        Check(
            "AgentCore ADOT",
            OK
            if (distro, configurator) == ("aws_distro", "aws_configurator") or in_runtime
            else WARN,
            f"OTEL_PYTHON_DISTRO={distro or '(unset)'}, "
            f"OTEL_PYTHON_CONFIGURATOR={configurator or '(unset)'}"
            + ("" if in_runtime else " (AgentCore expects aws_distro / aws_configurator)"),
        )
    )
    if not in_runtime:
        good = log_groups.startswith("/aws/bedrock-agentcore/runtimes/")
        out.append(
            Check(
                "AgentCore log group",
                OK if good else WARN,
                f"aws.log.group.names={log_groups}"
                if good
                else "OTEL_RESOURCE_ATTRIBUTES needs aws.log.group.names="
                "/aws/bedrock-agentcore/runtimes/<agent-id> for AgentCore Observability",
            )
        )
        named = bool(env.get("OTEL_SERVICE_NAME") or res.get("service.name"))
        out.append(
            Check(
                "AgentCore service.name",
                OK if named else WARN,
                "set"
                if named
                else "set OTEL_SERVICE_NAME or service.name; agents are listed by it",
            )
        )
    return out


def run(env: Mapping[str, str] | None = None, provider: Any = None) -> list[Check]:
    env = os.environ if env is None else env
    return [
        *check_provider(env, provider),
        *check_bedrock(),
        *check_exporter(env),
        *check_content_capture(env),
        *check_credentials(env),
        *check_agentcore(env),
    ]


def worst(checks: list[Check]) -> str:
    order = [OK, SKIP, INFO, WARN, FAIL]
    return max((c.status for c in checks), key=order.index, default=OK)
