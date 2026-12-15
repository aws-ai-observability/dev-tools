"""Collector-mode content redaction, generated from a ``RedactionPolicy`` (backlog E-03, ADR-0004).

The names the SDK redactor uses become Collector processors, so content stays out of every
backend a Collector routes to:

* ``transform/redact``: removes content attributes (``delete_key`` for exact names,
  ``delete_matching_keys`` for globs) and replaces content keys inside the remaining span events
  with the content placeholder.
* ``filter/content_events``: drops content events (Strands ``gen_ai.*.message``,
  ``gen_ai.choice``, ``gen_ai.client.inference.operation.details`` …).

Collector mode implements the ``remove`` policy, the default. Pattern detectors (secrets and PII
inside other values) and stack-trace path trimming run in the SDK and CLI.
"""

from __future__ import annotations

import re

from agentic_observability_aws.integrations.collector.ottl import _lit, _yaml_scalar
from agentic_observability_aws.processors.redactor.redactor import DEFAULT_POLICY, RedactionPolicy

TRANSFORM = "transform/redact"
FILTER = "filter/content_events"
PROCESSORS = (TRANSFORM, FILTER)
BEGIN = "  # BEGIN generated: redaction"
END = "  # END generated: redaction"


def _is_glob(pattern: str) -> bool:
    return any(c in pattern for c in "*?[")


def glob_regex(pattern: str) -> str:
    """An RE2 regular expression matching what ``fnmatch.fnmatchcase(name, pattern)`` matches.

    Supports ``*`` and ``?``, the wildcards the redaction policies use.
    """
    if "[" in pattern:
        raise ValueError(f"character classes are not supported in Collector mode: {pattern!r}")
    out = []
    for c in pattern:
        if c == "*":
            out.append(".*")
        elif c == "?":
            out.append(".")
        else:
            out.append(re.escape(c))
    return "^" + "".join(out) + "$"


def _check(policy: RedactionPolicy) -> None:
    if policy.content != "remove":
        raise ValueError(
            f"Collector mode implements content='remove'; got {policy.content!r} "
            "(use the SDK or CLI for 'mask', or omit redaction to keep content)"
        )


def span_statements(policy: RedactionPolicy = DEFAULT_POLICY) -> list[str]:
    _check(policy)
    return [
        f"delete_matching_keys(attributes, {_lit(glob_regex(n))})"
        if _is_glob(n)
        else f"delete_key(attributes, {_lit(n)})"
        for n in policy.content_attributes
    ]


def event_statements(policy: RedactionPolicy = DEFAULT_POLICY) -> list[str]:
    _check(policy)
    out = []
    for key in policy.content_event_keys:
        attr = f"attributes[{_lit(key)}]"
        out.append(f"set({attr}, {_lit(policy.content_placeholder)}) where {attr} != nil")
    return out


def event_conditions(policy: RedactionPolicy = DEFAULT_POLICY) -> list[str]:
    """``filter`` processor conditions: a span event matching any of them is dropped."""
    _check(policy)
    return [f"IsMatch(name, {_lit(glob_regex(n))})" for n in policy.content_events]


def render(policy: RedactionPolicy = DEFAULT_POLICY) -> str:
    """The redaction processors, indented to sit under ``processors:``."""
    lines = [
        BEGIN,
        "  # From the default RedactionPolicy (ADR-0004). Do not edit by hand.",
        "  # Pattern detectors and stack-trace path trimming run in the SDK and CLI.",
        f"  {FILTER}:",
        "    error_mode: propagate",
        "    traces:",
        "      spanevent:",
    ]
    lines += [f"        - {_yaml_scalar(c)}" for c in event_conditions(policy)]
    lines += [
        f"  {TRANSFORM}:",
        "    error_mode: propagate",
        "    trace_statements:",
        "      - context: span",
        "        statements:",
    ]
    lines += [f"          - {_yaml_scalar(s)}" for s in span_statements(policy)]
    lines += ["      - context: spanevent", "        statements:"]
    lines += [f"          - {_yaml_scalar(s)}" for s in event_statements(policy)]
    lines.append(END)
    return "\n".join(lines) + "\n"
