"""Convert between OpenTelemetry SDK ``ReadableSpan`` objects and the internal model."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from opentelemetry import trace as trace_api
from opentelemetry.sdk.resources import Resource as SdkResource
from opentelemetry.sdk.trace import Event as SdkEvent
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.util.instrumentation import InstrumentationScope
from opentelemetry.trace.status import Status as SdkStatus
from opentelemetry.trace.status import StatusCode

from agentic_observability_aws.core.model import (
    Attributes,
    AttrValue,
    Event,
    Link,
    Resource,
    Scope,
    Span,
    Status,
)

_KIND_TO_OTLP = {k: f"SPAN_KIND_{k.name}" for k in trace_api.SpanKind}
_OTLP_TO_KIND = {v: k for k, v in _KIND_TO_OTLP.items()}
_STATUS_TO_OTLP = {c: f"STATUS_CODE_{c.name}" for c in StatusCode}
_OTLP_TO_STATUS = {v: k for k, v in _STATUS_TO_OTLP.items()}


def _hex(i: int, width: int) -> str:
    return format(i, f"0{width}x")


def _attrs_in(attrs: Any) -> Attributes:
    if not attrs:
        return {}
    return {k: list(v) if isinstance(v, tuple) else v for k, v in attrs.items()}


def _sdk_value(v: AttrValue) -> Any:
    if isinstance(v, (str, bool, int, float)):
        return v
    if isinstance(v, list):
        items = [_sdk_value(x) for x in v]
        if all(isinstance(x, (str, bool, int, float)) for x in items):
            return items
        return json.dumps(v, default=str)
    if isinstance(v, bytes):
        return v.hex()
    return json.dumps(v, default=str)


def _attrs_out(attrs: Attributes) -> dict[str, Any]:
    return {k: _sdk_value(v) for k, v in attrs.items() if v is not None}


def _scope_from(scope: InstrumentationScope | None) -> Scope:
    if scope is None:
        return Scope()
    return Scope(
        name=scope.name,
        version=scope.version or "",
        attributes=_attrs_in(getattr(scope, "attributes", None)),
        schema_url=scope.schema_url or "",
    )


def from_readable(
    span: ReadableSpan,
    resources: dict[int, Resource] | None = None,
    scopes: dict[int, Scope] | None = None,
) -> Span:
    """Convert one finished SDK span. Pass the same dicts to share resource/scope objects."""
    ctx = span.get_span_context()
    if ctx is None:  # pragma: no cover - finished SDK spans always have a context
        raise ValueError("span has no context")
    res_key = id(span.resource)
    if resources is not None and res_key in resources:
        resource = resources[res_key]
    else:
        resource = Resource(
            attributes=_attrs_in(span.resource.attributes), schema_url=span.resource.schema_url
        )
        if resources is not None:
            resources[res_key] = resource
    scope_key = id(span.instrumentation_scope)
    if scopes is not None and scope_key in scopes:
        scope = scopes[scope_key]
    else:
        scope = _scope_from(span.instrumentation_scope)
        if scopes is not None:
            scopes[scope_key] = scope
    return Span(
        trace_id=_hex(ctx.trace_id, 32),
        span_id=_hex(ctx.span_id, 16),
        parent_span_id=_hex(span.parent.span_id, 16) if span.parent else "",
        name=span.name,
        kind=_KIND_TO_OTLP.get(span.kind, "SPAN_KIND_INTERNAL"),
        start_time_unix_nano=span.start_time or 0,
        end_time_unix_nano=span.end_time or 0,
        attributes=_attrs_in(span.attributes),
        events=[
            Event(name=e.name, time_unix_nano=e.timestamp or 0, attributes=_attrs_in(e.attributes))
            for e in span.events
        ],
        links=[
            Link(
                trace_id=_hex(lk.context.trace_id, 32),
                span_id=_hex(lk.context.span_id, 16),
                attributes=_attrs_in(lk.attributes),
            )
            for lk in span.links
        ],
        status=Status(
            code=_STATUS_TO_OTLP.get(span.status.status_code, "STATUS_CODE_UNSET"),
            message=span.status.description or "",
        ),
        trace_state=ctx.trace_state.to_header() if ctx.trace_state else "",
        resource=resource,
        scope=scope,
    )


def _context(
    trace_id: str, span_id: str, trace_state: str = "", remote: bool = False
) -> trace_api.SpanContext:
    return trace_api.SpanContext(
        trace_id=int(trace_id, 16),
        span_id=int(span_id, 16),
        is_remote=remote,
        trace_flags=trace_api.TraceFlags(trace_api.TraceFlags.SAMPLED),
        trace_state=trace_api.TraceState.from_header([trace_state]) if trace_state else None,
    )


def to_readable(
    span: Span,
    original: ReadableSpan | None = None,
    resources: dict[int, SdkResource] | None = None,
    scopes: dict[int, InstrumentationScope] | None = None,
) -> ReadableSpan:
    """Build an SDK span from the model. ``original`` supplies context, resource and scope."""
    if original is not None:
        context = original.get_span_context()
        parent = original.parent
        resource = original.resource
        scope = original.instrumentation_scope
    else:
        context = _context(span.trace_id, span.span_id, span.trace_state)
        parent = _context(span.trace_id, span.parent_span_id) if span.parent_span_id else None
        rkey, skey = id(span.resource), id(span.scope)
        if resources is not None and rkey in resources:
            resource = resources[rkey]
        else:
            resource = SdkResource(
                _attrs_out(span.resource.attributes), span.resource.schema_url or None
            )
            if resources is not None:
                resources[rkey] = resource
        if scopes is not None and skey in scopes:
            scope = scopes[skey]
        else:
            scope = InstrumentationScope(
                span.scope.name,
                span.scope.version or None,
                span.scope.schema_url or None,
                _attrs_out(span.scope.attributes) or None,
            )
            if scopes is not None:
                scopes[skey] = scope
    status_code = _OTLP_TO_STATUS.get(span.status.code, StatusCode.UNSET)
    links: Sequence[trace_api.Link] = [
        trace_api.Link(_context(lk.trace_id, lk.span_id, lk.trace_state), _attrs_out(lk.attributes))
        for lk in span.links
    ]
    return ReadableSpan(
        name=span.name,
        context=context,
        parent=parent,
        resource=resource,
        attributes=_attrs_out(span.attributes),
        events=[
            SdkEvent(e.name, _attrs_out(e.attributes), timestamp=e.time_unix_nano)
            for e in span.events
        ],
        links=links,
        kind=_OTLP_TO_KIND.get(span.kind, trace_api.SpanKind.INTERNAL),
        status=SdkStatus(
            status_code,
            span.status.message
            if status_code is StatusCode.ERROR and span.status.message
            else None,
        ),
        start_time=span.start_time_unix_nano,
        end_time=span.end_time_unix_nano,
        instrumentation_scope=scope,
    )
