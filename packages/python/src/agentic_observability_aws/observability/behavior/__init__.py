"""Deterministic heuristics over completed traces (v0.4, ADR-0009).

Evidence: captured Strands tool_loop/tool_error/multi_agent_graph fixtures. A repeated call is
not proof of an agent failure; findings describe observed patterns, never inferred correctness.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Any

from agentic_observability_aws.core.findings import Finding, Severity, sort_findings
from agentic_observability_aws.core.model import Span, TraceBatch
from agentic_observability_aws.observability.profiling import (
    peak_concurrency,
    profile_trace,
    valid_time,
)
from agentic_observability_aws.observability.topology import reconstruct_trace
from agentic_observability_aws.processors.enricher.errors import classify
from agentic_observability_aws.processors.enricher.fingerprint import fingerprint

MODEL_OPS = frozenset({"chat", "text_completion", "generate_content"})
BEHAVIOR_FLAG = "agentic_observability_aws.behavior.anomaly"


@dataclass(frozen=True)
class BehaviorOptions:
    repeat_threshold: int = 3
    retry_threshold: int = 3
    tool_call_threshold: int = 10
    tools_per_model_threshold: float = 5.0
    fan_out_threshold: int = 8
    slow_span_ms: float = 30_000

    def __post_init__(self) -> None:
        for key in (
            "repeat_threshold",
            "retry_threshold",
            "tool_call_threshold",
            "fan_out_threshold",
        ):
            value = getattr(self, key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 2:
                raise ValueError(f"{key} must be an integer >= 2")
        for key in ("tools_per_model_threshold", "slow_span_ms"):
            value = getattr(self, key)
            if (
                isinstance(value, bool)
                or not isinstance(value, int | float)
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError(f"{key} must be finite and > 0")


def _finding(code: str, span: Span, **context: Any) -> Finding:
    return Finding(
        code=code,
        severity=Severity.WARNING,
        check="behavior",
        message="Observed pattern exceeded the configured threshold; review the completed trace.",
        trace_id=span.trace_id,
        span_id=span.span_id,
        context=context,
    )


def _rules(spans: list[Span], opts: BehaviorOptions) -> list[Finding]:
    out: list[Finding] = []
    siblings: defaultdict[str, list[Span]] = defaultdict(list)
    by_id = {s.span_id: s for s in spans}
    ancestor_agent: dict[str, str | None] = {}

    def scope(s: Span) -> str:
        cur = s.parent_span_id
        path = []
        while cur in by_id and cur not in ancestor_agent:
            if by_id[cur].operation == "invoke_agent":
                ancestor_agent[cur] = cur
                break
            path.append(cur)
            cur = by_id[cur].parent_span_id
        agent = ancestor_agent.get(cur)
        for sid in path:
            ancestor_agent[sid] = agent
        return agent or s.parent_span_id

    for s in sorted(spans, key=lambda s: (s.start_time_unix_nano, s.span_id)):
        siblings[scope(s)].append(s)
        if classify(s) == "timeout":
            out.append(_finding("BEHAVIOR-TIMEOUT", s, evidence="error_class"))
        if (
            valid_time(s)
            and (s.end_time_unix_nano - s.start_time_unix_nano) / 1e6 >= opts.slow_span_ms
        ):
            out.append(_finding("BEHAVIOR-SLOW-SPAN", s, threshold_ms=opts.slow_span_ms))
    for group in siblings.values():
        tools = [s for s in group if s.operation == "execute_tool"]
        # Keep unknown arguments distinct: absent content is never evidence of identical calls.
        signatures = [
            (s.attributes.get("gen_ai.tool.name"), fingerprint(s) or s.span_id) for s in tools
        ]
        # Suffix lengths keep loop detection linear for fixed periods, including parallel work.
        sequential = [1] * len(tools)
        for i in range(len(tools) - 2, -1, -1):
            if tools[i].end_time_unix_nano <= tools[i + 1].start_time_unix_nano:
                sequential[i] = sequential[i + 1] + 1
        found = False
        for period in range(1, 5):
            repeats = [1] * (len(tools) + period)
            for i in range(len(tools) - 2 * period, -1, -1):
                if signatures[i : i + period] == signatures[i + period : i + 2 * period]:
                    repeats[i] = repeats[i + period] + 1
            for start in range(len(tools) - period * opts.repeat_threshold + 1):
                pattern = signatures[start : start + period]
                if any(not isinstance(name, str) or not name for name, _ in pattern):
                    continue
                n = min(repeats[start], sequential[start] // period)
                if n >= opts.repeat_threshold:
                    run = tools[start : start + n * period]
                    out.append(
                        _finding(
                            "BEHAVIOR-TOOL-LOOP",
                            run[0],
                            period=period,
                            repetitions=n,
                            span_ids=[s.span_id for s in run],
                        )
                    )
                    if period == 1:
                        out.append(
                            _finding(
                                "BEHAVIOR-STAGNATION",
                                run[0],
                                repeated_calls=n,
                                evidence="unchanged_tool_arguments",
                            )
                        )
                    found = True
                    break
            if found:
                break
        # Retry-like attempts: same operation + target + arguments, sequential, after errors.
        attempts: defaultdict[tuple[str, str, str], list[Span]] = defaultdict(list)
        for s in group:
            if s.operation in MODEL_OPS:
                target = s.attributes.get("gen_ai.request.model")
                digest = "model"  # heuristic: no comparison of prompt content
            elif s.operation == "execute_tool":
                target = s.attributes.get("gen_ai.tool.name")
                digest = fingerprint(s) or s.span_id
            else:
                continue
            if isinstance(target, str) and target:
                attempts[(s.operation or "", target, digest)].append(s)
        for seq in attempts.values():
            run = [seq[0]]
            for s in seq[1:]:
                previous = run[-1]
                if (
                    previous.status.code == "STATUS_CODE_ERROR"
                    and valid_time(previous)
                    and valid_time(s)
                    and previous.end_time_unix_nano <= s.start_time_unix_nano
                ):
                    run.append(s)
                else:
                    if len(run) >= opts.retry_threshold:
                        out.append(
                            _finding(
                                "BEHAVIOR-RETRY-AMPLIFICATION",
                                run[0],
                                attempts=len(run),
                                span_ids=[t.span_id for t in run],
                            )
                        )
                    run = [s]
            if len(run) >= opts.retry_threshold:
                out.append(
                    _finding(
                        "BEHAVIOR-RETRY-AMPLIFICATION",
                        run[0],
                        attempts=len(run),
                        span_ids=[t.span_id for t in run],
                    )
                )
        model_count = sum(s.operation in MODEL_OPS for s in group)
        if (
            len(tools) >= opts.tool_call_threshold
            and model_count > 0
            and len(tools) / model_count >= opts.tools_per_model_threshold
        ):
            out.append(
                _finding(
                    "BEHAVIOR-TOOL-AMPLIFICATION",
                    tools[0],
                    tool_calls=len(tools),
                    model_calls=model_count,
                )
            )
        work = [s for s in group if s.operation in MODEL_OPS | {"execute_tool", "invoke_agent"}]
        peak = peak_concurrency(
            [(s.start_time_unix_nano, s.end_time_unix_nano) for s in work if valid_time(s)]
        )
        if peak >= opts.fan_out_threshold:
            out.append(_finding("BEHAVIOR-FAN-OUT", work[0], peak_concurrency=peak))
    return out


def analyze_behavior(batch: TraceBatch, options: BehaviorOptions | None = None) -> dict[str, Any]:
    """Analyze completed traces without changing them. Outputs exclude names and content.

    Fragmentation and invalid structure are explicit. Behavioral rules are suppressed for
    duplicate IDs, cycles or invalid timestamps, whose ordering/grouping is ambiguous.
    """
    opts = options or BehaviorOptions()
    rows = []
    for trace_id, spans in sorted(batch.traces().items()):
        graph = reconstruct_trace(spans)
        profile = profile_trace(spans)
        findings = (
            _rules(spans, opts)
            if graph["structure_valid"] and not profile["invalid_time_span_ids"]
            else []
        )
        rows.append(
            {
                "trace_id": trace_id,
                "graph": graph,
                "profile": profile,
                "rules_evaluated": graph["structure_valid"]
                and not profile["invalid_time_span_ids"],
                "findings": [f.to_dict() for f in sort_findings(findings)],
            }
        )
    return {"schema_version": "1.0", "options": asdict(opts), "traces": rows}


def annotate_behavior(batch: TraceBatch, options: BehaviorOptions | None = None) -> dict[str, Any]:
    """Explicitly annotate roots for downstream sampling after a complete trace is assembled.

    Does not buffer spans or install a provider. Never call on an arbitrary streaming batch.
    """
    report = analyze_behavior(batch, options)
    flagged = {r["trace_id"] for r in report["traces"] if r["findings"]}
    for s in batch.spans():
        if s.is_root:
            s.attributes[BEHAVIOR_FLAG] = s.trace_id in flagged
    return report
