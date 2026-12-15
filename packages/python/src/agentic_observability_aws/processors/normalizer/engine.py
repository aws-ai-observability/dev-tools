"""Rule engine for ``rename``, ``remove``, ``provider_fixup`` and ``usage_rollup`` (backlog V-03).

Spans are processed one at a time in end order (children before parents), the order an SDK
exports them. Cross-span rules read a per-trace :class:`TraceState` built from the spans already
seen, so the same engine serves streaming (in-process exporter) and offline (CLI) input.
"""

from __future__ import annotations

import re
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from agentic_observability_aws.core.findings import Finding, Severity
from agentic_observability_aws.core.model import Scope, Span
from agentic_observability_aws.processors.normalizer.mapping import (
    ChildProviderDerivation,
    MappingFile,
    ProviderFixupRule,
    RemoveRule,
    RenameRule,
    RequestModelDerivation,
    UsageRollupRule,
)

CHECK = "normalize"


@dataclass
class Change:
    """One modification made to a span. Never carries attribute values that may be content."""

    rule: str
    action: str
    trace_id: str
    span_id: str
    span_name: str
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "action": self.action,
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "span_name": self.span_name,
            **({"detail": self.detail} if self.detail else {}),
        }


@dataclass
class Report:
    changes: list[Change] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    diagnoses: list[Any] = field(default_factory=list)
    """``reliability.failure.taxonomy.Diagnosis`` for each failing trace (A-02)."""
    trace_costs: dict[str, Decimal] = field(default_factory=dict)
    """trace ID → sum of the span cost estimates (B-04)."""

    def change(self, rule: str, action: str, span: Span, **detail: Any) -> None:
        self.changes.append(Change(rule, action, span.trace_id, span.span_id, span.name, detail))

    def extend(self, other: Report) -> None:
        self.changes.extend(other.changes)
        self.findings.extend(other.findings)
        self.diagnoses.extend(other.diagnoses)
        for trace_id, cost in other.trace_costs.items():
            self.trace_costs[trace_id] = self.trace_costs.get(trace_id, Decimal(0)) + cost


@dataclass
class TraceState:
    """What the engine has learned about one trace from the spans seen so far."""

    marked: dict[str, set[str]] = field(default_factory=dict)
    """rule id → span IDs that have a qualifying descendant (``usage_rollup``)."""
    child_provider: dict[str, str] = field(default_factory=dict)
    """span ID → provider named by one of its children (``provider_fixup``)."""
    session_id: str | None = None
    session_from_agent: bool = False
    failed: bool = False
    """Some span failed (or the agent repeated a tool call); see ``reliability.failure``."""
    evidence: list[Any] = field(default_factory=list)
    error_classes: dict[str, str] = field(default_factory=dict)
    tool_calls: Counter[tuple[str, str]] = field(default_factory=Counter)
    loops: dict[tuple[str, str], Any] = field(default_factory=dict)
    """(tool name, argument fingerprint) → the span where the call count reached the threshold."""
    cost: Decimal | None = None


class TraceStateStore:
    """Bounded LRU of per-trace state. Evicting a trace only weakens cross-span rules for it."""

    def __init__(self, max_traces: int = 10_000) -> None:
        if isinstance(max_traces, bool) or not isinstance(max_traces, int) or max_traces < 1:
            raise ValueError("max_traces must be a positive integer")
        self.max_traces = max_traces
        self._states: OrderedDict[str, TraceState] = OrderedDict()

    def get(self, trace_id: str) -> TraceState:
        st = self._states.get(trace_id)
        if st is None:
            st = TraceState()
            self._states[trace_id] = st
            if len(self._states) > self.max_traces:
                self._states.popitem(last=False)
        else:
            self._states.move_to_end(trace_id)
        return st

    def discard(self, trace_id: str) -> None:
        self._states.pop(trace_id, None)

    def __len__(self) -> int:
        return len(self._states)


def _matches(span: Span, attribute: str, equals: object) -> bool:
    return span.attributes.get(attribute) == equals


class RuleEngine:
    def __init__(self, mapping: MappingFile) -> None:
        self.mapping = mapping
        self._source_cache: dict[str, str | None] = {}
        self._reported_versions: set[tuple[str, str]] = set()
        self._framework_providers = frozenset(
            str(r.when.equals) for r in mapping.rules if isinstance(r, ProviderFixupRule)
        )
        self._model_patterns: dict[int, re.Pattern[str]] = {}
        for r in mapping.rules:
            if isinstance(r, ProviderFixupRule):
                for d in r.derive:
                    if isinstance(d, RequestModelDerivation):
                        self._model_patterns[id(d)] = re.compile(d.matches)

    # -- sources ----------------------------------------------------------------------------

    def source_of(self, scope: Scope) -> str | None:
        name = scope.name
        if name not in self._source_cache:
            found = None
            for source, spec in self.mapping.sources.items():
                if any(name.startswith(p) for p in spec.scope_name_prefixes):
                    found = source
                    break
            self._source_cache[name] = found
        return self._source_cache[name]

    def _check_version(self, source: str, span: Span, report: Report | None) -> None:
        version = span.scope.version
        if not version or report is None or (source, version) in self._reported_versions:
            return
        self._reported_versions.add((source, version))
        verified = {v for r in self.mapping.rules if (v := r.verified_version(source)) is not None}
        if version not in verified:
            report.findings.append(
                Finding(
                    code="MAPPING-VERSION-UNVERIFIED",
                    severity=Severity.INFO,
                    check=CHECK,
                    message=(
                        f"{source} {version} is not a version the {self.mapping.target} rules were "
                        f"verified against ({', '.join(sorted(verified))}); rules applied anyway"
                    ),
                    trace_id=span.trace_id,
                    span_id=span.span_id,
                    span_name=span.name,
                    context={"source": source, "version": version},
                )
            )

    # -- per-span ---------------------------------------------------------------------------

    def apply(self, span: Span, state: TraceState, report: Report | None = None) -> None:
        source = self.source_of(span.scope)
        if source is not None:
            self._check_version(source, span, report)
            for rule in self.mapping.rules:
                if source not in rule.source_names:
                    continue
                if isinstance(rule, RenameRule):
                    self._rename(rule, span, report)
                elif isinstance(rule, RemoveRule):
                    self._remove(rule, span, report)
                elif isinstance(rule, ProviderFixupRule):
                    self._provider_fixup(rule, span, state, report)
                elif isinstance(rule, UsageRollupRule):
                    self._usage_rollup(rule, span, state, report)
        self._observe(span, state)

    def _observe(self, span: Span, state: TraceState) -> None:
        """Record what later (ancestor) spans of this trace need to know about this span."""
        parent = span.parent_span_id
        if not parent:
            return
        for rule in self.mapping.rules:
            if isinstance(rule, UsageRollupRule):
                marked = state.marked.setdefault(rule.id, set())
                carries = _matches(span, rule.descendant.attribute, rule.descendant.equals) and any(
                    k.startswith(rule.usage_prefix) for k in span.attributes
                )
                if carries or span.span_id in marked:
                    marked.add(parent)
        provider = span.attributes.get("gen_ai.provider.name")
        if isinstance(provider, str) and provider and provider not in self._framework_providers:
            state.child_provider.setdefault(parent, provider)

    def _rename(self, rule: RenameRule, span: Span, report: Report | None) -> None:
        attrs = span.attributes
        if rule.from_ not in attrs:
            return
        value = attrs.pop(rule.from_)
        conflict = rule.to in attrs
        differs = conflict and attrs[rule.to] != value
        if not conflict or rule.on_conflict == "keep_source":
            attrs[rule.to] = value
        if report is not None:
            detail: dict[str, Any] = {"from": rule.from_, "to": rule.to}
            if conflict:
                detail["conflict"] = rule.on_conflict + (" (values differed)" if differs else "")
            report.change(rule.id, "rename", span, **detail)

    def _remove(self, rule: RemoveRule, span: Span, report: Report | None) -> None:
        removed = [a for a in rule.attributes if a in span.attributes]
        for a in removed:
            del span.attributes[a]
        if removed and report is not None:
            report.change(rule.id, "remove", span, attributes=removed)

    def _provider_fixup(
        self, rule: ProviderFixupRule, span: Span, state: TraceState, report: Report | None
    ) -> None:
        attrs = span.attributes
        if not _matches(span, rule.when.attribute, rule.when.equals):
            return
        original = attrs[rule.when.attribute]
        if span.operation not in rule.model_operations:
            del attrs[rule.when.attribute]
            if report is not None:
                report.change(
                    rule.id, "remove", span, attribute=rule.when.attribute, value=original
                )
            return
        provider, via = self._derive(rule, span, state)
        if provider is not None:
            attrs[rule.when.attribute] = provider
            if report is not None:
                report.change(
                    rule.id, "replace", span, attribute=rule.when.attribute, value=provider, via=via
                )
            return
        del attrs[rule.when.attribute]
        if report is not None:
            report.change(rule.id, "remove", span, attribute=rule.when.attribute, value=original)
            report.findings.append(
                Finding(
                    code="GENAI-PROVIDER-UNKNOWN",
                    severity=Severity.WARNING,
                    check=CHECK,
                    message=(
                        f"{rule.when.attribute}={original!r} names the framework, and the model "
                        "provider could not be derived; the attribute was removed"
                    ),
                    trace_id=span.trace_id,
                    span_id=span.span_id,
                    span_name=span.name,
                    context={
                        "rule": rule.id,
                        "request_model": attrs.get("gen_ai.request.model"),
                    },
                )
            )

    def _derive(
        self, rule: ProviderFixupRule, span: Span, state: TraceState
    ) -> tuple[str | None, str]:
        for d in rule.derive:
            if isinstance(d, ChildProviderDerivation):
                p = state.child_provider.get(span.span_id)
                if p:
                    return p, "child_provider"
            elif isinstance(d, RequestModelDerivation):
                model = span.attributes.get("gen_ai.request.model")
                if isinstance(model, str) and self._model_patterns[id(d)].search(model):
                    return d.provider, "request_model"
        return None, ""

    def _usage_rollup(
        self, rule: UsageRollupRule, span: Span, state: TraceState, report: Report | None
    ) -> None:
        if not _matches(span, rule.span.attribute, rule.span.equals):
            return
        if span.span_id not in state.marked.get(rule.id, ()):
            return
        attrs = span.attributes
        moved = [k for k in attrs if k.startswith(rule.usage_prefix)]
        for k in moved:
            target = rule.rollup_prefix + k[len(rule.usage_prefix) :]
            value = attrs.pop(k)
            attrs.setdefault(target, value)
        if moved and report is not None:
            report.change(rule.id, "usage_rollup", span, attributes=moved)
