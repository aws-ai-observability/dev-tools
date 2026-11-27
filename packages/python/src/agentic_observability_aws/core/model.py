"""Internal span model (backlog V-01).

A small, mutable representation of OTLP trace data that every component works on: the OTLP JSON
loader, the rule engine, the validator, the redactor and the in-process exporter wrapper.

IDs are lowercase hex strings, as in the OTLP JSON encoding. Attribute values are plain Python
values: ``str``, ``bool``, ``int``, ``float``, ``bytes``, ``list`` (OTLP ``arrayValue``) or
``dict`` (OTLP ``kvlistValue``). ``int`` and ``float`` stay distinct so that a round trip keeps
``intValue`` and ``doubleValue`` apart.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

AttrValue = Any
"""An OTLP ``AnyValue`` as a Python value (see the module docstring)."""

Attributes = dict[str, AttrValue]

SPAN_KINDS = (
    "SPAN_KIND_UNSPECIFIED",
    "SPAN_KIND_INTERNAL",
    "SPAN_KIND_SERVER",
    "SPAN_KIND_CLIENT",
    "SPAN_KIND_PRODUCER",
    "SPAN_KIND_CONSUMER",
)
STATUS_CODES = ("STATUS_CODE_UNSET", "STATUS_CODE_OK", "STATUS_CODE_ERROR")


@dataclass
class Resource:
    attributes: Attributes = field(default_factory=dict)
    dropped_attributes_count: int = 0
    schema_url: str = ""


@dataclass
class Scope:
    name: str = ""
    version: str = ""
    attributes: Attributes = field(default_factory=dict)
    dropped_attributes_count: int = 0
    schema_url: str = ""


@dataclass
class Event:
    name: str
    time_unix_nano: int = 0
    attributes: Attributes = field(default_factory=dict)
    dropped_attributes_count: int = 0


@dataclass
class Link:
    trace_id: str
    span_id: str
    trace_state: str = ""
    attributes: Attributes = field(default_factory=dict)
    dropped_attributes_count: int = 0
    flags: int | None = None


@dataclass
class Status:
    code: str = "STATUS_CODE_UNSET"
    message: str = ""


@dataclass(eq=False)
class Span:
    """One span. Identity is (trace_id, span_id); equality is object identity."""

    trace_id: str
    span_id: str
    name: str
    parent_span_id: str = ""
    kind: str = "SPAN_KIND_INTERNAL"
    start_time_unix_nano: int = 0
    end_time_unix_nano: int = 0
    attributes: Attributes = field(default_factory=dict)
    events: list[Event] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    status: Status = field(default_factory=Status)
    trace_state: str = ""
    flags: int | None = None
    dropped_attributes_count: int = 0
    dropped_events_count: int = 0
    dropped_links_count: int = 0
    resource: Resource = field(default_factory=Resource)
    scope: Scope = field(default_factory=Scope)

    @property
    def is_root(self) -> bool:
        return not self.parent_span_id

    @property
    def operation(self) -> str | None:
        op = self.attributes.get("gen_ai.operation.name")
        return op if isinstance(op, str) else None

    def ref(self) -> str:
        """Short human-readable reference used in findings."""
        return f"{self.name} ({self.span_id})"


@dataclass
class ScopeSpans:
    scope: Scope
    spans: list[Span] = field(default_factory=list)
    schema_url: str = ""


@dataclass
class ResourceSpans:
    resource: Resource
    scope_spans: list[ScopeSpans] = field(default_factory=list)
    schema_url: str = ""


@dataclass
class TraceBatch:
    """One ``ExportTraceServiceRequest``: resource → scope → spans, in input order."""

    resource_spans: list[ResourceSpans] = field(default_factory=list)

    def spans(self) -> Iterator[Span]:
        for rs in self.resource_spans:
            for ss in rs.scope_spans:
                yield from ss.spans

    def traces(self) -> dict[str, list[Span]]:
        """Spans grouped by trace ID, in input order."""
        out: dict[str, list[Span]] = {}
        for s in self.spans():
            out.setdefault(s.trace_id, []).append(s)
        return out

    def __len__(self) -> int:
        return sum(len(ss.spans) for rs in self.resource_spans for ss in rs.scope_spans)


def end_order(spans: list[Span]) -> list[Span]:
    """Spans in the order an SDK would export them: by end time, children before parents.

    The rule engine is written for streaming input, where a span's descendants have already been
    seen when it ends. Offline input is replayed in this order so both modes share one code path.
    """
    by_id = {s.span_id: s for s in spans}
    depth: dict[str, int] = {}

    def _depth(s: Span) -> int:
        seen: set[str] = set()
        d = 0
        cur = s
        while cur.parent_span_id and cur.parent_span_id in by_id and cur.span_id not in seen:
            seen.add(cur.span_id)
            cur = by_id[cur.parent_span_id]
            d += 1
        return d

    for s in spans:
        depth[s.span_id] = _depth(s)
    return sorted(spans, key=lambda s: (s.end_time_unix_nano, -depth[s.span_id]))
