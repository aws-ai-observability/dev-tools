"""Propagate ``session.id`` to root spans that lack it (backlog V-11, ADR-0005).

CloudWatch Omni groups sessions only by ``session.id`` on each turn's root span. A Strands graph
root (``invoke_graph``) has none, although its agents do. The enricher copies the value from the
first ``invoke_agent`` span of the trace that carries one (or, failing that, any span), onto a
root span without one. Roots end last, so their descendants have been seen by then.
"""

from __future__ import annotations

from agentic_observability_aws.core.model import Span
from agentic_observability_aws.processors.normalizer.engine import Report, TraceState

RULE_ID = "enrich-root-session-id"
SESSION_ID = "session.id"


def observe(span: Span, state: TraceState) -> None:
    value = span.attributes.get(SESSION_ID)
    if not isinstance(value, str) or not value:
        return
    is_agent = span.operation == "invoke_agent"
    if state.session_id is None or (is_agent and not state.session_from_agent):
        state.session_id = value
        state.session_from_agent = is_agent


def enrich(span: Span, state: TraceState, report: Report | None = None) -> None:
    if span.is_root and SESSION_ID not in span.attributes and state.session_id:
        span.attributes[SESSION_ID] = state.session_id
        if report is not None:
            report.change(RULE_ID, "set", span, attribute=SESSION_ID)
