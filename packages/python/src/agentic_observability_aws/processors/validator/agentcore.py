"""Amazon Bedrock AgentCore correlation checks (backlog A-01).

Facts from the AgentCore developer guide (Add observability to your AgentCore resources):

* AgentCore Runtime sets resource attributes on the agent's telemetry, including
  ``cloud.platform = aws_bedrock_agentcore``, ``cloud.resource_id`` (endpoint ARN) and
  ``aws.log.group.names = /aws/bedrock-agentcore/runtimes/<agent-id>-<endpoint>``.
* It emits an ``AgentCore.Runtime.Invoke`` span (operation ``InvokeAgentRuntime``) that is the
  first span in each trace; the agent's spans sit beneath it. That only happens when the agent's
  instrumentation (ADOT) continues the incoming trace context.
* Sessions are carried as OTel baggage ``session.id``.
* Agents hosted elsewhere report to AgentCore Observability by setting ``aws.log.group.names`` to
  an ``/aws/bedrock-agentcore/runtimes/...`` log group and a ``service.name``.

The checks run only on traces whose resource identifies them as AgentCore telemetry.
"""

from __future__ import annotations

from typing import Any

from agentic_observability_aws.core import attributes as A
from agentic_observability_aws.core.findings import Finding, Severity
from agentic_observability_aws.core.model import Resource, Span, TraceBatch

CHECK = "agentcore"
PLATFORM = "aws_bedrock_agentcore"
LOG_GROUP_PREFIX = "/aws/bedrock-agentcore/"
INVOKE_SPAN = "AgentCore.Runtime.Invoke"
RUNTIME, EXTERNAL = "runtime", "external"


def _f(code: str, severity: Severity, message: str, span: Span, **ctx: Any) -> Finding:
    return Finding(
        code=code,
        severity=severity,
        check=CHECK,
        message=message,
        trace_id=span.trace_id,
        span_id=span.span_id,
        span_name=span.name,
        context=dict(ctx),
    )


def hosting(resource: Resource) -> str | None:
    """``runtime`` (hosted in AgentCore Runtime), ``external`` (reports to AgentCore
    Observability from elsewhere) or ``None``."""
    attrs = resource.attributes
    if attrs.get("cloud.platform") == PLATFORM:
        return RUNTIME
    groups = attrs.get("aws.log.group.names")
    names = groups if isinstance(groups, list | tuple) else [groups]
    if any(isinstance(g, str) and g.startswith(LOG_GROUP_PREFIX) for g in names):
        return EXTERNAL
    return None


def check_trace(trace: list[Span]) -> list[Finding]:
    modes = {m for m in (hosting(s.resource) for s in trace) if m}
    if not modes:
        return []
    mode = RUNTIME if RUNTIME in modes else EXTERNAL
    ids = {s.span_id for s in trace}
    local_roots = sorted(
        (s for s in trace if s.parent_span_id not in ids), key=lambda s: s.start_time_unix_nano
    )
    invoke = next((s for s in trace if s.name == INVOKE_SPAN), None)
    out: list[Finding] = []
    if mode == RUNTIME:
        for s in local_roots:
            if s is invoke:
                continue
            if not s.parent_span_id:
                out.append(
                    _f(
                        "AGENTCORE-TRACE-NOT-CONTINUED",
                        Severity.ERROR,
                        "span starts a new trace inside AgentCore Runtime: the agent's spans "
                        f"should sit beneath {INVOKE_SPAN}. Run the agent under ADOT "
                        "(opentelemetry-instrument) so it continues the incoming trace context",
                        s,
                    )
                )
            elif invoke is not None:
                out.append(
                    _f(
                        "AGENTCORE-NOT-UNDER-INVOKE",
                        Severity.WARNING,
                        f"span's parent is not in this trace although {INVOKE_SPAN} is: the agent "
                        "continued a different context than the invocation",
                        s,
                        parent_span_id=s.parent_span_id,
                        invoke_span_id=invoke.span_id,
                    )
                )
    if not any(isinstance(s.attributes.get(A.SESSION_ID), str) for s in trace if s is not invoke):
        first = local_roots[0] if local_roots else trace[0]
        out.append(
            _f(
                "AGENTCORE-SESSION-ID-MISSING",
                Severity.WARNING,
                "no agent span carries session.id, so AgentCore cannot group this trace into a "
                "session. Invoke with runtimeSessionId (header "
                "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id) or set baggage session.id",
                first,
                hosting=mode,
            )
        )
    if mode == EXTERNAL:
        names = {s.resource.attributes.get("service.name") for s in trace}
        if any(not isinstance(n, str) or n.startswith("unknown_service") for n in names):
            out.append(
                _f(
                    "AGENTCORE-SERVICE-NAME-MISSING",
                    Severity.WARNING,
                    "resource has no service.name; AgentCore Observability lists agents by it. "
                    "Set it in OTEL_RESOURCE_ATTRIBUTES or OTEL_SERVICE_NAME",
                    trace[0],
                )
            )
    return out


def run(batch: TraceBatch) -> list[Finding]:
    out: list[Finding] = []
    for trace in batch.traces().values():
        out += check_trace(trace)
    return out
