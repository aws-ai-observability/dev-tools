"""Cross-span and source-specific checks (backlog V-04, ADR-0007).

Only rules Weaver's per-signal advisors cannot express live here: they need more than one span,
or knowledge of a specific source's behaviour.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict

from agentic_observability_aws.core.findings import Finding, Severity
from agentic_observability_aws.core.model import Span, TraceBatch

CHECK = "cross-span"
USAGE_PREFIX = "gen_ai.usage."
FRAMEWORK_PROVIDERS = frozenset({"strands-agents"})
MODEL_OPERATIONS = frozenset({"chat", "text_completion", "generate_content"})
_TRACE_ID = re.compile(r"^[0-9a-f]{32}$")
_SPAN_ID = re.compile(r"^[0-9a-f]{16}$")


def _f(
    code: str, severity: Severity, message: str, span: Span | None = None, **ctx: object
) -> Finding:
    return Finding(
        code=code,
        severity=severity,
        check=CHECK,
        message=message,
        trace_id=span.trace_id if span else "",
        span_id=span.span_id if span else "",
        span_name=span.name if span else "",
        context=dict(ctx),
    )


def _has_usage(span: Span) -> bool:
    return any(k.startswith(USAGE_PREFIX) for k in span.attributes)


def check_ids(batch: TraceBatch) -> list[Finding]:
    out: list[Finding] = []
    seen: Counter[tuple[str, str]] = Counter()
    for s in batch.spans():
        seen[(s.trace_id, s.span_id)] += 1
        if not _TRACE_ID.match(s.trace_id) or set(s.trace_id) == {"0"}:
            out.append(
                _f("TRACE-ID-INVALID", Severity.ERROR, "trace ID is not 32 non-zero hex digits", s)
            )
        if not _SPAN_ID.match(s.span_id) or set(s.span_id) == {"0"}:
            out.append(
                _f("SPAN-ID-INVALID", Severity.ERROR, "span ID is not 16 non-zero hex digits", s)
            )
        if s.parent_span_id and not _SPAN_ID.match(s.parent_span_id):
            out.append(
                _f(
                    "PARENT-SPAN-ID-INVALID",
                    Severity.ERROR,
                    "parent span ID is not 16 hex digits",
                    s,
                )
            )
    reported: set[tuple[str, str]] = set()
    for s in batch.spans():
        key = (s.trace_id, s.span_id)
        if seen[key] > 1 and key not in reported:
            reported.add(key)
            out.append(
                _f("SPAN-ID-DUPLICATE", Severity.ERROR, f"span ID appears {seen[key]} times", s)
            )
    return out


def check_timestamps(batch: TraceBatch) -> list[Finding]:
    out: list[Finding] = []
    for s in batch.spans():
        if s.start_time_unix_nano <= 0 or s.end_time_unix_nano <= 0:
            out.append(_f("TIMESTAMP-MISSING", Severity.ERROR, "start or end time is missing", s))
        elif s.end_time_unix_nano < s.start_time_unix_nano:
            out.append(
                _f("TIMESTAMP-END-BEFORE-START", Severity.ERROR, "span ends before it starts", s)
            )
        for e in s.events:
            if e.time_unix_nano <= 0:
                out.append(
                    _f(
                        "TIMESTAMP-MISSING",
                        Severity.ERROR,
                        f"event {e.name!r} has no time",
                        s,
                        event=e.name,
                    )
                )
    return out


def check_parents(trace: list[Span]) -> list[Finding]:
    """A trace whose local spans have no parent in the batch more than once is fragmented.

    A single span with an absent parent is a normal local root (or has a remote parent, like
    ``AgentCore.Runtime.Invoke``); two or more mean spans were lost or mis-parented.
    """
    ids = {s.span_id for s in trace}
    dangling = [s for s in trace if s.parent_span_id and s.parent_span_id not in ids]
    roots = [s for s in trace if not s.parent_span_id]
    if len(dangling) + len(roots) <= 1:
        return []
    return [
        _f(
            "TRACE-PARENT-MISSING",
            Severity.WARNING,
            "parent span is not in the batch, and the trace has another root: spans were lost or "
            "mis-parented",
            s,
            parent_span_id=s.parent_span_id,
        )
        for s in dangling
    ]


def check_usage_double_count(trace: list[Span]) -> list[Finding]:
    by_id = {s.span_id: s for s in trace}
    with_usage = {s.span_id for s in trace if _has_usage(s)}
    flagged: dict[str, str] = {}
    for sid in with_usage:
        cur = by_id[sid]
        seen = {sid}
        while cur.parent_span_id in by_id and cur.parent_span_id not in seen:
            seen.add(cur.parent_span_id)
            cur = by_id[cur.parent_span_id]
            if cur.span_id in with_usage:
                flagged.setdefault(cur.span_id, sid)
    return [
        _f(
            "GENAI-USAGE-DOUBLE-COUNT",
            Severity.WARNING,
            "span carries gen_ai.usage.* and so does a descendant; backends that sum usage across "
            "spans count these tokens twice",
            by_id[ancestor],
            descendant_span_id=descendant,
        )
        for ancestor, descendant in sorted(flagged.items())
    ]


def check_root_session(trace: list[Span]) -> list[Finding]:
    if not any("session.id" in s.attributes for s in trace):
        return []
    return [
        _f(
            "SESSION-ROOT-MISSING",
            Severity.WARNING,
            "descendants carry session.id but the root span does not; session grouping by root "
            "span (CloudWatch Omni) loses this trace",
            s,
        )
        for s in trace
        if s.is_root and "session.id" not in s.attributes
    ]


def check_provider(trace: list[Span]) -> list[Finding]:
    out = []
    for s in trace:
        for key in ("gen_ai.provider.name", "gen_ai.system"):
            value = s.attributes.get(key)
            if value in FRAMEWORK_PROVIDERS:
                out.append(
                    _f(
                        "GENAI-PROVIDER-IS-FRAMEWORK",
                        Severity.WARNING,
                        f"{key}={value!r} names the agent framework, not the model provider",
                        s,
                        attribute=key,
                    )
                )
        if s.operation in MODEL_OPERATIONS and s.kind == "SPAN_KIND_INTERNAL":
            out.append(
                _f(
                    "GENAI-MODEL-SPAN-NOT-CLIENT",
                    Severity.INFO,
                    f"{s.operation} span has kind INTERNAL; the conventions use CLIENT for model "
                    "calls",
                    s,
                )
            )
    return out


def _tool_arguments(span: Span) -> str | None:
    args = span.attributes.get("gen_ai.tool.call.arguments")
    if args is None:
        for e in span.events:
            if e.name == "gen_ai.tool.message" and "content" in e.attributes:
                args = e.attributes["content"]
                break
    if args is None:
        return None
    text = args if isinstance(args, str) else json.dumps(args, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def check_repeated_tool_calls(trace: list[Span], threshold: int = 3) -> list[Finding]:
    groups: defaultdict[tuple[str, str], list[Span]] = defaultdict(list)
    for s in trace:
        if s.operation != "execute_tool":
            continue
        name = s.attributes.get("gen_ai.tool.name")
        digest = _tool_arguments(s)
        if isinstance(name, str) and digest is not None:
            groups[(name, digest)].append(s)
    out = []
    for (name, digest), spans in sorted(groups.items()):
        if len(spans) >= threshold:
            first = min(spans, key=lambda s: s.start_time_unix_nano)
            out.append(
                _f(
                    "TOOL-REPEATED-IDENTICAL-CALL",
                    Severity.WARNING,
                    f"tool {name!r} was called {len(spans)} times with identical arguments",
                    first,
                    tool=name,
                    count=len(spans),
                    arguments_sha256_prefix=digest,
                    span_ids=[s.span_id for s in spans],
                )
            )
    return out


def run(batch: TraceBatch, *, repeated_tool_threshold: int = 3) -> list[Finding]:
    out = check_ids(batch) + check_timestamps(batch)
    for trace in batch.traces().values():
        out += check_parents(trace)
        out += check_usage_double_count(trace)
        out += check_root_session(trace)
        out += check_provider(trace)
        out += check_repeated_tool_calls(trace, repeated_tool_threshold)
    return out
