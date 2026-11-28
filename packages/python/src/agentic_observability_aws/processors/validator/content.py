"""Content-exposure checks (backlog V-06, ADR-0004).

Findings name the attribute, event and detector, never the matched value.
"""

from __future__ import annotations

import re

from agentic_observability_aws.core.findings import Finding, Severity
from agentic_observability_aws.core.model import AttrValue, Span, TraceBatch
from agentic_observability_aws.processors.redactor.detectors import (
    BUILTIN_DETECTORS,
    Detector,
    find_all,
)
from agentic_observability_aws.processors.redactor.redactor import (
    DEFAULT_CONTENT_ATTRIBUTES,
    DEFAULT_CONTENT_EVENTS,
    STACKTRACE_KEYS,
    NamePatterns,
)

CHECK = "content"
_ABS_PATH_IN_TRACE = re.compile(r'File "(?:/|[A-Za-z]:\\)')
_DETECTORS: tuple[Detector, ...] = tuple(BUILTIN_DETECTORS.values())
_CONTENT_ATTRS = NamePatterns(DEFAULT_CONTENT_ATTRIBUTES)
_CONTENT_EVENTS = NamePatterns(DEFAULT_CONTENT_EVENTS)


def _f(code: str, severity: Severity, message: str, span: Span, **ctx: object) -> Finding:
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


def _strings(value: AttrValue) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    return []


def _detectors_in(value: AttrValue) -> set[str]:
    return {name for text in _strings(value) for _, _, name in find_all(text, _DETECTORS)}


def check_span(span: Span) -> list[Finding]:
    out: list[Finding] = []
    content_attrs = sorted(k for k in span.attributes if _CONTENT_ATTRS.matches(k))
    if content_attrs:
        out.append(
            _f(
                "CONTENT-ATTRIBUTE-PRESENT",
                Severity.WARNING,
                f"span records message or tool content in attributes: {', '.join(content_attrs)}",
                span,
                attributes=content_attrs,
            )
        )
    content_events = sorted({e.name for e in span.events if _CONTENT_EVENTS.matches(e.name)})
    if content_events:
        out.append(
            _f(
                "CONTENT-EVENT-PRESENT",
                Severity.WARNING,
                f"span records message content in events: {', '.join(content_events)}",
                span,
                events=content_events,
            )
        )

    locations: list[tuple[str, str]] = []  # (where, detector)
    for key, value in span.attributes.items():
        locations += [(f"attribute {key}", d) for d in sorted(_detectors_in(value))]
    for ev in span.events:
        for key, value in ev.attributes.items():
            locations += [(f"event {ev.name} / {key}", d) for d in sorted(_detectors_in(value))]
            if (
                key in STACKTRACE_KEYS
                and isinstance(value, str)
                and _ABS_PATH_IN_TRACE.search(value)
            ):
                out.append(
                    _f(
                        "STACKTRACE-ABSOLUTE-PATH",
                        Severity.INFO,
                        "exception stack trace contains absolute file paths",
                        span,
                        event=ev.name,
                    )
                )
    if span.status.message:
        locations += [("status message", d) for d in sorted(_detectors_in(span.status.message))]
    for where, detector in locations:
        out.append(
            _f(
                "SENSITIVE-VALUE-DETECTED",
                Severity.ERROR,
                f"{where} contains a value matching detector '{detector}' (value not shown)",
                span,
                location=where,
                detector=detector,
            )
        )
    return out


def run(batch: TraceBatch) -> list[Finding]:
    return [f for s in batch.spans() for f in check_span(s)]
