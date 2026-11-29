"""Classify failed spans (backlog B-05) using ``specifications/reliability-models/error-classes@1``.

Sets ``agentic_observability_aws.error.class`` on spans with ERROR status or a guardrail
intervention. Runs before redaction, because the exception type lives on an event.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cache
from typing import Any

import yaml

from agentic_observability_aws.core import attributes as A
from agentic_observability_aws.core.model import Span
from agentic_observability_aws.core.specs import ERROR_CLASSES, reliability_model_path

RULE_ID = "classify-error"
OTHER = "other"
GUARDRAIL_BLOCKED = "guardrail_blocked"
_HTTP_STATUS = ("http.response.status_code", "http.status_code")


@dataclass(frozen=True)
class ErrorClass:
    name: str
    description: str = ""
    types: frozenset[str] = field(default_factory=frozenset)
    http_status: frozenset[int] = field(default_factory=frozenset)
    finish_reasons: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class ErrorClasses:
    id: str
    classes: tuple[ErrorClass, ...]

    def get(self, name: str) -> ErrorClass | None:
        return next((c for c in self.classes if c.name == name), None)


def parse_error_classes(doc: Any) -> ErrorClasses:
    if not isinstance(doc, dict) or doc.get("schema_version") != 1:
        raise ValueError("error classes: expected schema_version 1")
    classes = []
    for name, body in (doc.get("classes") or {}).items():
        body = body or {}
        classes.append(
            ErrorClass(
                name=name,
                description=str(body.get("description", "")),
                types=frozenset(str(t) for t in body.get("types") or ()),
                http_status=frozenset(int(s) for s in body.get("http_status") or ()),
                finish_reasons=frozenset(str(r) for r in body.get("finish_reasons") or ()),
            )
        )
    return ErrorClasses(id=str(doc.get("id", "")), classes=tuple(classes))


@cache
def load_error_classes(name: str = ERROR_CLASSES) -> ErrorClasses:
    return parse_error_classes(yaml.safe_load(reliability_model_path(name).read_text()))


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, list | tuple):
        yield from (v for v in value if isinstance(v, str))


def error_types(span: Span) -> list[str]:
    """Type names on the span, each also in its short form (``botocore.errorfactory.X`` → ``X``)."""
    names = list(_strings(span.attributes.get(A.ERROR_TYPE)))
    for e in span.events:
        if e.name == "exception":
            names += _strings(e.attributes.get("exception.type"))
    out: list[str] = []
    for n in names:
        for candidate in (n, n.rsplit(".", 1)[-1]):
            if candidate and candidate not in out:
                out.append(candidate)
    return out


def guardrail_blocked(span: Span, classes: ErrorClasses) -> bool:
    if span.attributes.get(A.GUARDRAIL_INTERVENED) is True:
        return True
    rule = classes.get(GUARDRAIL_BLOCKED)
    reasons = set(_strings(span.attributes.get(A.FINISH_REASONS)))
    return bool(rule and reasons & rule.finish_reasons)


def _status(span: Span) -> int | None:
    for key in _HTTP_STATUS:
        v = span.attributes.get(key)
        if isinstance(v, int) and not isinstance(v, bool):
            return v
        if isinstance(v, str) and v.isdigit():
            return int(v)
    return None


def classify(span: Span, classes: ErrorClasses | None = None) -> str | None:
    """The span's error class, or ``None`` when the span did not fail."""
    classes = classes or load_error_classes()
    if guardrail_blocked(span, classes):
        return GUARDRAIL_BLOCKED
    if span.status.code != "STATUS_CODE_ERROR":
        return None
    types = error_types(span)
    for c in classes.classes:
        if c.types and any(t in c.types for t in types):
            return c.name
    status = _status(span)
    if status is not None:
        for c in classes.classes:
            if status in c.http_status:
                return c.name
    return OTHER


def enrich(span: Span, error_class: str | None, report: Any = None) -> None:
    if error_class is None or span.attributes.get(A.ERROR_CLASS) == error_class:
        return
    span.attributes[A.ERROR_CLASS] = error_class
    if report is not None:
        report.change(RULE_ID, "set", span, attribute=A.ERROR_CLASS, value=error_class)
