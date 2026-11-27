"""OTLP/JSON ``ExportTraceServiceRequest`` loader and writer (backlog V-01).

Follows the OTLP JSON encoding: lowerCamelCase field names, hex trace and span IDs, 64-bit
integers as decimal strings, enums as their names. Integer enum values are accepted on input.
Unknown fields are ignored, missing fields take their protobuf defaults.
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from typing import IO, Any

from agentic_observability_aws.core.model import (
    SPAN_KINDS,
    STATUS_CODES,
    Attributes,
    AttrValue,
    Event,
    Link,
    Resource,
    ResourceSpans,
    Scope,
    ScopeSpans,
    Span,
    Status,
    TraceBatch,
)


class OtlpJsonError(ValueError):
    """The input is not a well-formed OTLP/JSON trace request."""


# --- AnyValue ----------------------------------------------------------------------------------


def decode_value(v: Any) -> AttrValue:
    if not isinstance(v, dict) or not v:
        return None
    if "stringValue" in v:
        return str(v["stringValue"])
    if "boolValue" in v:
        b = v["boolValue"]
        return b if isinstance(b, bool) else str(b).lower() == "true"
    if "intValue" in v:
        return int(v["intValue"])
    if "doubleValue" in v:
        d = v["doubleValue"]
        return float(d) if not isinstance(d, str) else float(d.replace("Infinity", "inf"))
    if "arrayValue" in v:
        return [decode_value(x) for x in (v["arrayValue"] or {}).get("values", [])]
    if "kvlistValue" in v:
        return decode_attributes((v["kvlistValue"] or {}).get("values", []))
    if "bytesValue" in v:
        return base64.b64decode(v["bytesValue"])
    return None


def encode_value(v: AttrValue) -> dict[str, Any]:
    if isinstance(v, bool):
        return {"boolValue": v}
    if isinstance(v, int):
        return {"intValue": str(v)}
    if isinstance(v, float):
        return {"doubleValue": v}
    if isinstance(v, str):
        return {"stringValue": v}
    if isinstance(v, bytes):
        return {"bytesValue": base64.b64encode(v).decode("ascii")}
    if isinstance(v, (list, tuple)):
        return {"arrayValue": {"values": [encode_value(x) for x in v]}}
    if isinstance(v, dict):
        return {"kvlistValue": {"values": encode_attributes(v)}}
    if v is None:
        return {}
    return {"stringValue": str(v)}


def decode_attributes(items: Any) -> Attributes:
    out: Attributes = {}
    for a in items or []:
        if isinstance(a, dict) and "key" in a:
            out[str(a["key"])] = decode_value(a.get("value"))
    return out


def encode_attributes(attrs: Attributes) -> list[dict[str, Any]]:
    return [{"key": k, "value": encode_value(v)} for k, v in attrs.items()]


# --- helpers -----------------------------------------------------------------------------------


def _int(v: Any, default: int = 0) -> int:
    if v is None or v == "":
        return default
    try:
        return int(v)
    except (TypeError, ValueError) as e:
        raise OtlpJsonError(f"expected an integer, got {v!r}") from e


def _id(v: Any) -> str:
    """Normalise an ID to lowercase hex. Base64 IDs (protobuf JSON mapping) are converted."""
    if not v:
        return ""
    s = str(v)
    if all(c in "0123456789abcdefABCDEF" for c in s):
        return s.lower()
    try:
        return base64.b64decode(s, validate=True).hex()
    except ValueError:
        return s  # kept as-is; the validator reports it


def _enum(v: Any, names: tuple[str, ...], default: str) -> str:
    if v is None or v == "":
        return default
    if isinstance(v, int) or (isinstance(v, str) and v.isdigit()):
        i = int(v)
        return names[i] if 0 <= i < len(names) else default
    return str(v)


# --- decode ------------------------------------------------------------------------------------


def _resource(d: Any) -> Resource:
    d = d or {}
    return Resource(
        attributes=decode_attributes(d.get("attributes")),
        dropped_attributes_count=_int(d.get("droppedAttributesCount")),
    )


def _scope(d: Any) -> Scope:
    d = d or {}
    return Scope(
        name=str(d.get("name", "")),
        version=str(d.get("version", "")),
        attributes=decode_attributes(d.get("attributes")),
        dropped_attributes_count=_int(d.get("droppedAttributesCount")),
    )


def _span(d: dict[str, Any], resource: Resource, scope: Scope) -> Span:
    status = d.get("status") or {}
    flags = d.get("flags")
    return Span(
        trace_id=_id(d.get("traceId")),
        span_id=_id(d.get("spanId")),
        parent_span_id=_id(d.get("parentSpanId")),
        name=str(d.get("name", "")),
        kind=_enum(d.get("kind"), SPAN_KINDS, "SPAN_KIND_UNSPECIFIED"),
        start_time_unix_nano=_int(d.get("startTimeUnixNano")),
        end_time_unix_nano=_int(d.get("endTimeUnixNano")),
        attributes=decode_attributes(d.get("attributes")),
        events=[
            Event(
                name=str(e.get("name", "")),
                time_unix_nano=_int(e.get("timeUnixNano")),
                attributes=decode_attributes(e.get("attributes")),
                dropped_attributes_count=_int(e.get("droppedAttributesCount")),
            )
            for e in d.get("events") or []
        ],
        links=[
            Link(
                trace_id=_id(lk.get("traceId")),
                span_id=_id(lk.get("spanId")),
                trace_state=str(lk.get("traceState", "")),
                attributes=decode_attributes(lk.get("attributes")),
                dropped_attributes_count=_int(lk.get("droppedAttributesCount")),
                flags=_int(lk["flags"]) if lk.get("flags") is not None else None,
            )
            for lk in d.get("links") or []
        ],
        status=Status(
            code=_enum(status.get("code"), STATUS_CODES, "STATUS_CODE_UNSET"),
            message=str(status.get("message", "")),
        ),
        trace_state=str(d.get("traceState", "")),
        flags=_int(flags) if flags is not None else None,
        dropped_attributes_count=_int(d.get("droppedAttributesCount")),
        dropped_events_count=_int(d.get("droppedEventsCount")),
        dropped_links_count=_int(d.get("droppedLinksCount")),
        resource=resource,
        scope=scope,
    )


def from_dict(data: Any) -> TraceBatch:
    if not isinstance(data, dict) or "resourceSpans" not in data:
        raise OtlpJsonError("not an OTLP/JSON trace request: missing 'resourceSpans'")
    batch = TraceBatch()
    for rs in data.get("resourceSpans") or []:
        resource = _resource(rs.get("resource"))
        resource.schema_url = str(rs.get("schemaUrl", ""))
        out_rs = ResourceSpans(resource=resource, schema_url=resource.schema_url)
        for ss in rs.get("scopeSpans") or rs.get("instrumentationLibrarySpans") or []:
            scope = _scope(ss.get("scope") or ss.get("instrumentationLibrary"))
            scope.schema_url = str(ss.get("schemaUrl", ""))
            out_ss = ScopeSpans(scope=scope, schema_url=scope.schema_url)
            for sp in ss.get("spans") or []:
                if not isinstance(sp, dict):
                    raise OtlpJsonError("span entries must be objects")
                out_ss.spans.append(_span(sp, resource, scope))
            out_rs.scope_spans.append(out_ss)
        batch.resource_spans.append(out_rs)
    return batch


def loads(text: str | bytes) -> TraceBatch:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise OtlpJsonError(f"invalid JSON: {e}") from e
    return from_dict(data)


def load(path: str | Path) -> TraceBatch:
    """Load a file. ``-`` reads standard input. JSON Lines (one request per line) is merged."""
    if str(path) == "-":
        text = sys.stdin.read()
    else:
        text = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if len(lines) < 2:
            raise OtlpJsonError(f"invalid JSON: {e}") from e
        merged = TraceBatch()  # JSON Lines, as written by the Collector file exporter
        for line in lines:
            merged.resource_spans.extend(loads(line).resource_spans)
        return merged
    return from_dict(data)


# --- encode ------------------------------------------------------------------------------------


def _encode_resource(r: Resource) -> dict[str, Any]:
    out: dict[str, Any] = {"attributes": encode_attributes(r.attributes)}
    if r.dropped_attributes_count:
        out["droppedAttributesCount"] = r.dropped_attributes_count
    return out


def _encode_scope(s: Scope) -> dict[str, Any]:
    out: dict[str, Any] = {"name": s.name}
    if s.version:
        out["version"] = s.version
    if s.attributes:
        out["attributes"] = encode_attributes(s.attributes)
    if s.dropped_attributes_count:
        out["droppedAttributesCount"] = s.dropped_attributes_count
    return out


def encode_span(s: Span) -> dict[str, Any]:
    out: dict[str, Any] = {
        "traceId": s.trace_id,
        "spanId": s.span_id,
        "name": s.name,
        "kind": s.kind,
        "startTimeUnixNano": str(s.start_time_unix_nano),
        "endTimeUnixNano": str(s.end_time_unix_nano),
    }
    if s.parent_span_id:
        out["parentSpanId"] = s.parent_span_id
    if s.trace_state:
        out["traceState"] = s.trace_state
    if s.flags is not None:
        out["flags"] = s.flags
    if s.attributes:
        out["attributes"] = encode_attributes(s.attributes)
    if s.events:
        out["events"] = [
            {
                "name": e.name,
                "timeUnixNano": str(e.time_unix_nano),
                **({"attributes": encode_attributes(e.attributes)} if e.attributes else {}),
                **(
                    {"droppedAttributesCount": e.dropped_attributes_count}
                    if e.dropped_attributes_count
                    else {}
                ),
            }
            for e in s.events
        ]
    if s.links:
        out["links"] = [
            {
                "traceId": lk.trace_id,
                "spanId": lk.span_id,
                **({"traceState": lk.trace_state} if lk.trace_state else {}),
                **({"attributes": encode_attributes(lk.attributes)} if lk.attributes else {}),
                **({"flags": lk.flags} if lk.flags is not None else {}),
            }
            for lk in s.links
        ]
    status: dict[str, Any] = {}
    if s.status.code != "STATUS_CODE_UNSET":
        status["code"] = s.status.code
    if s.status.message:
        status["message"] = s.status.message
    out["status"] = status
    for key, val in (
        ("droppedAttributesCount", s.dropped_attributes_count),
        ("droppedEventsCount", s.dropped_events_count),
        ("droppedLinksCount", s.dropped_links_count),
    ):
        if val:
            out[key] = val
    return out


def to_dict(batch: TraceBatch) -> dict[str, Any]:
    return {
        "resourceSpans": [
            {
                "resource": _encode_resource(rs.resource),
                **({"schemaUrl": rs.schema_url} if rs.schema_url else {}),
                "scopeSpans": [
                    {
                        "scope": _encode_scope(ss.scope),
                        **({"schemaUrl": ss.schema_url} if ss.schema_url else {}),
                        "spans": [encode_span(s) for s in ss.spans],
                    }
                    for ss in rs.scope_spans
                ],
            }
            for rs in batch.resource_spans
        ]
    }


def dumps(batch: TraceBatch, *, indent: int | None = 2) -> str:
    return json.dumps(to_dict(batch), indent=indent, sort_keys=indent is not None) + "\n"


def dump(batch: TraceBatch, fp: IO[str]) -> None:
    fp.write(dumps(batch))
