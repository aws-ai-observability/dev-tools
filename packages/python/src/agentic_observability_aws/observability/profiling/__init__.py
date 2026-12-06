"""Interval-based execution profiling of completed traces; times are observed wall times."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from agentic_observability_aws.core.model import Span


def union_ns(intervals: list[tuple[int, int]]) -> int:
    """Length of the union of half-open intervals (concurrency is counted once)."""
    total = 0
    end = 0
    for start, stop in sorted(intervals):
        if stop > start:
            total += max(0, stop - max(start, end))
            end = max(end, stop)
    return total


def peak_concurrency(intervals: list[tuple[int, int]]) -> int:
    events = [(t, d) for a, b in intervals if b > a for t, d in ((a, 1), (b, -1))]
    active = peak = 0
    for _, delta in sorted(events):  # ends before starts at equal timestamps
        active += delta
        peak = max(peak, active)
    return peak


def valid_time(s: Span) -> bool:
    return 0 < s.start_time_unix_nano <= s.end_time_unix_nano


def profile_trace(spans: list[Span]) -> dict[str, Any]:
    """No mutation; no span names, payloads, error messages or attribute values in the report.

    Work means leaf spans, not CPU time. Self time subtracts the union of direct children,
    clipped to the parent's interval. Partial/invalid traces must be checked via reconstruction.
    """
    valid = [s for s in spans if valid_time(s)]
    children: defaultdict[str, list[Span]] = defaultdict(list)
    for s in valid:
        if s.parent_span_id:
            children[s.parent_span_id].append(s)
    wall = (
        max(s.end_time_unix_nano for s in valid) - min(s.start_time_unix_nano for s in valid)
        if valid
        else 0
    )
    leaves = [s for s in valid if not children[s.span_id]]
    intervals = [(s.start_time_unix_nano, s.end_time_unix_nano) for s in leaves]
    active = union_ns(intervals)
    origin = min((s.start_time_unix_nano for s in valid), default=0)
    timeline = []
    for s in sorted(valid, key=lambda s: (s.start_time_unix_nano, s.span_id)):
        a, b = s.start_time_unix_nano, s.end_time_unix_nano
        covered = union_ns(
            [
                (max(a, c.start_time_unix_nano), min(b, c.end_time_unix_nano))
                for c in children[s.span_id]
            ]
        )
        timeline.append(
            {
                "span_id": s.span_id,
                "start_offset_ns": a - origin,
                "duration_ns": b - a,
                "self_ns": b - a - covered,
            }
        )
    return {
        "wall_ns": wall,
        "work_ns": sum(b - a for a, b in intervals),
        "active_ns": active,
        "uncovered_ns": wall - active,
        "peak_concurrency": peak_concurrency(intervals),
        "invalid_time_span_ids": sorted(s.span_id for s in spans if not valid_time(s)),
        "timeline": timeline,
    }
