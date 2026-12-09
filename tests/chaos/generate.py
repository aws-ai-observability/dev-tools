"""Generate deterministic synthetic request/tool traces; no fault execution or live calls."""

import json
from pathlib import Path

from agentic_observability_aws import dump_otlp_json
from agentic_observability_aws.core.model import (
    Resource,
    ResourceSpans,
    Scope,
    ScopeSpans,
    Span,
    Status,
    TraceBatch,
)

root = Path(__file__).resolve().parents[2]
base = 1796688000000000000
second = 1000000000
metadata = {
    "schema_version": "1.0",
    "id": "mock-tool-timeout-001",
    "tool": "mock",
    "fault": "timeout",
    "service_name": "checkout-agent",
}
for phase, offset in [("baseline", 0), ("experiment", 10), ("recovery", 20)]:
    metadata[phase] = {
        "start_unix_nano": str(base + offset * second),
        "end_unix_nano": str(base + (offset + 10) * second),
    }


def make(durations, errors=()):
    spans = []
    for phase, offset in enumerate([0, 10, 20]):
        for i, duration in enumerate(durations[phase]):
            idx = phase * 10 + i + 1
            start = base + (offset + i * 2) * second
            resource = Resource({"service.name": "checkout-agent"})
            rootspan = Span(
                trace_id=f"{idx:032x}",
                span_id=f"{idx:016x}",
                name="synthetic request",
                start_time_unix_nano=start,
                end_time_unix_nano=start + int(duration * 1e6),
                resource=resource,
                status=Status(
                    "STATUS_CODE_ERROR" if (phase, i) in errors else "STATUS_CODE_OK"
                ),
                attributes={
                    "gen_ai.operation.name": "invoke_agent",
                    "gen_ai.input.messages": "SYNTHETIC PRIVATE CONTENT",
                },
            )
            child = Span(
                trace_id=rootspan.trace_id,
                span_id=f"{idx + 100:016x}",
                parent_span_id=rootspan.span_id,
                name="synthetic tool",
                start_time_unix_nano=start,
                end_time_unix_nano=rootspan.end_time_unix_nano,
                resource=resource,
                status=Status(rootspan.status.code),
                attributes={
                    "gen_ai.operation.name": "execute_tool",
                    "gen_ai.tool.name": "mock_lookup",
                },
            )
            if rootspan.status.code == "STATUS_CODE_ERROR":
                child.attributes["error.type"] = "TimeoutError"
            spans.extend([rootspan, child])
    return TraceBatch(
        [
            ResourceSpans(s.resource, [ScopeSpans(Scope("synthetic-chaos"), [s])])
            for s in spans
        ]
    )


cases = {
    "recovered": make([[100] * 3, [500] * 3, [100] * 3], [(1, 0), (1, 1), (1, 2)]),
    "not-recovered": make([[100] * 3, [500] * 3, [100, 100, 500]], [(1, 0), (2, 2)]),
    "latency-only": make([[100] * 3, [500] * 3, [100] * 3]),
    "no-effect": make([[100] * 3, [100] * 3, [100] * 3]),
    "unknown": make([[100] * 3, [500] * 3, [100] * 3]),
    "empty": TraceBatch(),
    "partial": make([[100] * 3, [500] * 3, [100] * 3]),
    "conflict": make([[100] * 3, [500] * 3, [100] * 3]),
    "zero-baseline": make([[0] * 3, [100] * 3, [0] * 3]),
}
next(cases["unknown"].spans()).status = Status()
next(cases["partial"].spans()).parent_span_id = "f" * 16
next(cases["conflict"].spans()).attributes[
    "agentic_observability_aws.experiment.id"
] = "another-experiment"
for name, batch in cases.items():
    path = root / "tests/chaos/cases" / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"experiment": metadata, "otlp": json.loads(dump_otlp_json(batch))},
            indent=2,
        )
        + "\n"
    )
folder = root / "examples/chaos"
folder.mkdir(exist_ok=True)
(folder / "experiment.json").write_text(json.dumps(metadata, indent=2) + "\n")
(folder / "mock-traces.json").write_text(dump_otlp_json(cases["recovered"]))
