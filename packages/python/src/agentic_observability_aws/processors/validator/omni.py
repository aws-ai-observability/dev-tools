"""``omni`` validation profile: CloudWatch OTLP endpoint limits and Omni session grouping
(backlog V-05, ADR-0005).

Limits from https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-OTLPEndpoint.html
(checked 2026-11-27). Sizes are measured on the compact OTLP/JSON encoding, which the endpoint
accepts; the protobuf encoding of the same data is smaller, so these checks are conservative.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping

from agentic_observability_aws.core import otlp_json
from agentic_observability_aws.core.findings import Finding, Severity
from agentic_observability_aws.core.model import Span, TraceBatch

CHECK = "omni"
MAX_SPAN_BYTES = 200 * 1024
MAX_SPANS_PER_REQUEST = 10_000
MAX_RESOURCE_SCOPE_BYTES = 16 * 1024
MAX_REQUEST_BYTES = 5 * 1024 * 1024
MAX_AGE_NS = 14 * 24 * 3600 * 10**9
MAX_FUTURE_NS = 2 * 3600 * 10**9
PROTOCOL_ENV = ("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL", "OTEL_EXPORTER_OTLP_PROTOCOL")


def _size(obj: object) -> int:
    return len(json.dumps(obj, separators=(",", ":")).encode())


def _f(
    code: str,
    message: str,
    span: Span | None = None,
    severity: Severity = Severity.ERROR,
    **ctx: object,
) -> Finding:
    """Endpoint-limit violations are errors: the CloudWatch OTLP endpoint rejects them."""
    return Finding(
        code=code,
        severity=severity,
        check=CHECK,
        message=message,
        trace_id=span.trace_id if span else "",
        span_id=span.span_id if span else "",
        span_name=span.name if span else "",
        context=dict(ctx),
    )


def check_protocol(env: Mapping[str, str]) -> list[Finding]:
    for var in PROTOCOL_ENV:
        value = env.get(var)
        if value:
            if value.strip().lower() == "grpc":
                return [
                    _f(
                        "OMNI-PROTOCOL-NOT-HTTP",
                        f"{var}=grpc: the CloudWatch OTLP endpoints accept HTTP only "
                        "(http/protobuf or http/json)",
                        variable=var,
                    )
                ]
            return []
    return []


def run(
    batch: TraceBatch,
    *,
    now_ns: int | None = None,
    env: Mapping[str, str] | None = None,
) -> list[Finding]:
    now = time.time_ns() if now_ns is None else now_ns
    out: list[Finding] = []

    total = len(batch)
    if total > MAX_SPANS_PER_REQUEST:
        out.append(
            _f(
                "OMNI-REQUEST-TOO-MANY-SPANS",
                f"{total} spans in one request; the limit is {MAX_SPANS_PER_REQUEST}",
                spans=total,
            )
        )
    request_bytes = _size(otlp_json.to_dict(batch))
    if request_bytes > MAX_REQUEST_BYTES:
        out.append(
            _f(
                "OMNI-REQUEST-TOO-LARGE",
                f"request is {request_bytes} bytes uncompressed; the limit is {MAX_REQUEST_BYTES}",
                bytes=request_bytes,
            )
        )

    for rs in batch.resource_spans:
        resource_bytes = _size(otlp_json.encode_attributes(rs.resource.attributes))
        for ss in rs.scope_spans:
            scope_bytes = _size(
                {
                    "name": ss.scope.name,
                    "version": ss.scope.version,
                    "attributes": otlp_json.encode_attributes(ss.scope.attributes),
                }
            )
            if resource_bytes + scope_bytes > MAX_RESOURCE_SCOPE_BYTES:
                out.append(
                    _f(
                        "OMNI-RESOURCE-SCOPE-TOO-LARGE",
                        f"resource + scope '{ss.scope.name}' is {resource_bytes + scope_bytes} "
                        f"bytes; the limit is {MAX_RESOURCE_SCOPE_BYTES}",
                        bytes=resource_bytes + scope_bytes,
                        scope=ss.scope.name,
                    )
                )

    for s in batch.spans():
        span_bytes = _size(otlp_json.encode_span(s))
        if span_bytes > MAX_SPAN_BYTES:
            out.append(
                _f(
                    "OMNI-SPAN-TOO-LARGE",
                    f"span is {span_bytes} bytes; the limit is {MAX_SPAN_BYTES}",
                    s,
                    bytes=span_bytes,
                )
            )
        for label, ts in (("start", s.start_time_unix_nano), ("end", s.end_time_unix_nano)):
            if ts and not (now - MAX_AGE_NS <= ts <= now + MAX_FUTURE_NS):
                out.append(
                    _f(
                        "OMNI-TIMESTAMP-OUT-OF-WINDOW",
                        f"{label} time is outside the accepted window (14 days past to 2 hours "
                        "ahead); the endpoint rejects it",
                        s,
                        which=label,
                    )
                )
                break
        if s.is_root and "session.id" not in s.attributes:
            out.append(
                _f(
                    "OMNI-ROOT-SESSION-MISSING",
                    "root span has no session.id; Omni groups sessions only by session.id on the "
                    "root span of each turn (spans are accepted, but not grouped into a session)",
                    s,
                    Severity.WARNING,
                )
            )

    out += check_protocol(os.environ if env is None else env)
    return out
