"""Content-free fingerprint of tool-call arguments (backlog V-16).

Redaction removes ``gen_ai.tool.call.arguments`` and tool message events, which repeated-call
detection needs. Before redaction, the pipeline stores a SHA-256 prefix of the arguments in
``agentic_observability_aws.tool.call.fingerprint``; the prefix identifies identical calls without
revealing the arguments.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from agentic_observability_aws.core import attributes as A
from agentic_observability_aws.core.model import Span

RULE_ID = "fingerprint-tool-arguments"


def _arguments(span: Span) -> Any:
    args = span.attributes.get("gen_ai.tool.call.arguments")
    if args is None:
        for e in span.events:
            if e.name == "gen_ai.tool.message" and "content" in e.attributes:
                return e.attributes["content"]
    return args


def fingerprint(span: Span) -> str | None:
    """The fingerprint of a tool span: computed from its arguments, or the one stored earlier."""
    if span.operation != "execute_tool":
        return None
    args = _arguments(span)
    if args is None:
        stored = span.attributes.get(A.TOOL_CALL_FINGERPRINT)
        return stored if isinstance(stored, str) else None
    text = args if isinstance(args, str) else json.dumps(args, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def enrich(span: Span, report: Any = None) -> str | None:
    digest = fingerprint(span)
    if digest is not None and span.attributes.get(A.TOOL_CALL_FINGERPRINT) != digest:
        span.attributes[A.TOOL_CALL_FINGERPRINT] = digest
        if report is not None:
            report.change(RULE_ID, "set", span, attribute=A.TOOL_CALL_FINGERPRINT)
    return digest
