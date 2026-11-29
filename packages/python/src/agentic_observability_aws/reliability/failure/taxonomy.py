"""Failure taxonomy v1 (backlog A-02): one category per failing trace, with evidence and confidence.

Data: ``specifications/reliability-models/failure-taxonomy@1.yaml``. Categories: infrastructure,
model, agent, tool, memory, unknown.

Evidence is collected span by span, in end order, so the same code serves the streaming pipeline
(state per trace, diagnosis when the root ends) and offline batches. The root cause is the failing
span with explicit evidence that ended first.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cache
from typing import Any

import yaml

from agentic_observability_aws.core import attributes as A
from agentic_observability_aws.core.model import Span
from agentic_observability_aws.core.specs import FAILURE_TAXONOMY, reliability_model_path

INFRASTRUCTURE, MODEL, AGENT, TOOL, MEMORY, UNKNOWN = (
    "infrastructure",
    "model",
    "agent",
    "tool",
    "memory",
    "unknown",
)
HIGH, MEDIUM, LOW = "high", "medium", "low"
ERROR = "STATUS_CODE_ERROR"


@dataclass(frozen=True)
class Category:
    name: str
    description: str = ""
    error_classes: frozenset[str] = field(default_factory=frozenset)
    finish_reasons: frozenset[str] = field(default_factory=frozenset)
    operations: frozenset[str] = field(default_factory=frozenset)
    rpc_methods: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class Taxonomy:
    id: str
    categories: dict[str, Category]
    repeated_tool_call_threshold: int = 3

    def cat(self, name: str) -> Category:
        return self.categories.get(name) or Category(name)


def parse_taxonomy(doc: Any) -> Taxonomy:
    if not isinstance(doc, dict) or doc.get("schema_version") != 1:
        raise ValueError("failure taxonomy: expected schema_version 1")
    cats: dict[str, Category] = {}
    threshold = 3

    def fs(body: dict[str, Any], key: str) -> frozenset[str]:
        return frozenset(str(v) for v in body.get(key) or ())

    for name, body in (doc.get("categories") or {}).items():
        body = body or {}
        cats[name] = Category(
            name=name,
            description=str(body.get("description", "")).strip(),
            error_classes=fs(body, "error_classes"),
            finish_reasons=fs(body, "finish_reasons"),
            operations=fs(body, "operations"),
            rpc_methods=fs(body, "rpc_methods"),
        )
        threshold = int(body.get("repeated_tool_call_threshold", threshold))
    missing = {INFRASTRUCTURE, MODEL, AGENT, TOOL, MEMORY, UNKNOWN} - set(cats)
    if missing:
        raise ValueError(f"failure taxonomy: missing categories {sorted(missing)}")
    return Taxonomy(str(doc.get("id", "")), cats, threshold)


@cache
def load_taxonomy(name: str = FAILURE_TAXONOMY) -> Taxonomy:
    return parse_taxonomy(yaml.safe_load(reliability_model_path(name).read_text()))


@dataclass(frozen=True)
class Evidence:
    category: str
    signal: str
    """Human-readable, never content (attribute names, classes, counts)."""
    span_id: str
    span_name: str
    end_time_unix_nano: int
    explicit: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "signal": self.signal,
            "span_id": self.span_id,
            "span_name": self.span_name,
            "explicit": self.explicit,
        }


@dataclass(frozen=True)
class Diagnosis:
    trace_id: str
    category: str
    confidence: str
    outcome: str
    """``failed``: the root span failed or was blocked. ``recovered``: a span failed but the root
    did not. ``incomplete``: the root span was not seen."""
    span_id: str = ""
    span_name: str = ""
    error_class: str | None = None
    evidence: tuple[Evidence, ...] = ()
    taxonomy: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "category": self.category,
            "confidence": self.confidence,
            "outcome": self.outcome,
            "span_id": self.span_id,
            "span_name": self.span_name,
            "error_class": self.error_class,
            "taxonomy": self.taxonomy,
            "evidence": [e.to_dict() for e in self.evidence],
        }


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, list | tuple):
        yield from (v for v in value if isinstance(v, str))


def is_failure(span: Span, error_class: str | None) -> bool:
    return (
        span.status.code == ERROR
        or error_class is not None
        or span.attributes.get(A.TOOL_STATUS) == "error"
    )


def span_evidence(span: Span, error_class: str | None, taxonomy: Taxonomy) -> list[Evidence]:
    """Evidence contributed by one span on its own."""

    def ev(category: str, signal: str, explicit: bool = True) -> Evidence:
        return Evidence(
            category, signal, span.span_id, span.name, span.end_time_unix_nano, explicit
        )

    op = span.operation or ""
    out: list[Evidence] = []
    infra, model, tool, memory, agent = (
        taxonomy.cat(n) for n in (INFRASTRUCTURE, MODEL, TOOL, MEMORY, AGENT)
    )
    reasons = sorted(set(_strings(span.attributes.get(A.FINISH_REASONS))) & model.finish_reasons)
    if reasons and op in model.operations:
        out.append(ev(MODEL, f"finish reason {reasons[0]}"))
    if not is_failure(span, error_class):
        return out
    if error_class in infra.error_classes:
        out.append(ev(INFRASTRUCTURE, f"error class {error_class}"))
    elif op in tool.operations:
        out.append(ev(TOOL, "tool call failed" + (f" ({error_class})" if error_class else "")))
    elif op in memory.operations or span.attributes.get("rpc.method") in memory.rpc_methods:
        out.append(ev(MEMORY, f"memory operation failed ({op or span.attributes['rpc.method']})"))
    elif error_class in model.error_classes:
        out.append(ev(MODEL, f"error class {error_class}"))
    elif op in model.operations:
        out.append(ev(MODEL, f"{op} span failed" + (f" ({error_class})" if error_class else "")))
    elif op in agent.operations:
        out.append(ev(AGENT, f"{op} span failed with no failing child", explicit=False))
    return out


def repeated_call_evidence(span: Span, count: int) -> Evidence:
    name = span.attributes.get(A.TOOL_NAME, "?")
    return Evidence(
        AGENT,
        f"tool {name!r} called {count} times with identical arguments",
        span.span_id,
        span.name,
        span.end_time_unix_nano,
    )


def diagnose(
    trace_id: str,
    evidence: list[Evidence],
    *,
    failed: bool,
    root: Span | None,
    error_classes: dict[str, str] | None = None,
    taxonomy: Taxonomy | None = None,
) -> Diagnosis | None:
    """``None`` when the trace has no failure. ``error_classes``: span ID → class."""
    if not failed:
        return None
    tax = taxonomy or load_taxonomy()
    if root is None:
        outcome = "incomplete"
    elif root.status.code == ERROR or (error_classes or {}).get(root.span_id):
        outcome = "failed"
    else:
        outcome = "recovered"
    explicit = [e for e in evidence if e.explicit]
    pool = explicit or evidence
    if not pool:
        span_id = root.span_id if root else ""
        return Diagnosis(
            trace_id,
            UNKNOWN,
            LOW,
            outcome,
            span_id=span_id,
            span_name=root.name if root else "",
            taxonomy=tax.id,
        )
    first = min(pool, key=lambda e: e.end_time_unix_nano)
    categories = {e.category for e in explicit}
    if not explicit:
        confidence = LOW
    elif len(categories) == 1:
        confidence = HIGH
    else:
        confidence = MEDIUM
    return Diagnosis(
        trace_id,
        first.category,
        confidence,
        outcome,
        span_id=first.span_id,
        span_name=first.span_name,
        error_class=(error_classes or {}).get(first.span_id),
        evidence=tuple(sorted(evidence, key=lambda e: e.end_time_unix_nano)),
        taxonomy=tax.id,
    )
