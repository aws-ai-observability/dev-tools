"""Content-free trace reconstruction and dependency edges, including broken traces."""

from __future__ import annotations

from collections import Counter
from typing import Any

from agentic_observability_aws.core.model import Span


def reconstruct_trace(spans: list[Span]) -> dict[str, Any]:
    """Reconstruct one trace. Missing parents may be remote parents; links are not parenting.

    Cycles and duplicate IDs are reported rather than silently repairing the source. Iterative
    traversal handles deep traces. Outputs contain only identifiers, counts and timestamps.
    """
    counts = Counter(s.span_id for s in spans)
    by_id = {s.span_id: s for s in spans}
    cycles: set[tuple[str, ...]] = set()
    visited: set[str] = set()
    for sid in sorted(by_id):
        path: dict[str, int] = {}
        cur = sid
        while cur in by_id and cur not in visited and cur not in path:
            path[cur] = len(path)
            cur = by_id[cur].parent_span_id
        if cur in path:
            cycles.add(tuple(sorted(list(path)[path[cur] :])))
        visited.update(path)
    dangling = sorted(
        s.span_id for s in spans if s.parent_span_id not in by_id and s.parent_span_id
    )
    duplicates = sorted(sid for sid, n in counts.items() if n > 1)
    return {
        "span_count": len(spans),
        "roots": sorted(s.span_id for s in spans if not s.parent_span_id),
        "missing_parent_span_ids": dangling,
        "duplicate_span_ids": duplicates,
        "cycles": [list(c) for c in sorted(cycles)],
        "structure_valid": not (duplicates or cycles),
        "parent_edges": sorted(
            [[s.parent_span_id, s.span_id] for s in spans if s.parent_span_id in by_id]
        ),
        "links": sorted(
            [[s.span_id, link.trace_id, link.span_id] for s in spans for link in s.links]
        ),
        "outside_parent_span_ids": sorted(
            s.span_id
            for s in spans
            if s.parent_span_id in by_id
            and (
                s.start_time_unix_nano < by_id[s.parent_span_id].start_time_unix_nano
                or s.end_time_unix_nano > by_id[s.parent_span_id].end_time_unix_nano
            )
        ),
    }
