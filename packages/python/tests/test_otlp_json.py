"""V-01: OTLP/JSON loader and writer."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from conftest import ALL_FIXTURES, FIXTURES, load

from agentic_observability_aws.core import otlp_json
from agentic_observability_aws.core.model import end_order


def _canonical(d: object) -> object:
    """Comparable form of an OTLP/JSON document: empty status objects dropped."""
    if isinstance(d, dict):
        return {k: _canonical(v) for k, v in d.items() if not (k == "status" and v == {})}
    if isinstance(d, list):
        return [_canonical(v) for v in d]
    return d


@pytest.mark.parametrize("fixture", ALL_FIXTURES)
def test_round_trip_preserves_every_fixture(fixture: str) -> None:
    original = json.loads((FIXTURES / fixture).read_text())
    batch = load(fixture)
    assert _canonical(otlp_json.to_dict(batch)) == _canonical(original)
    assert otlp_json.to_dict(otlp_json.loads(otlp_json.dumps(batch))) == otlp_json.to_dict(batch)


def test_span_model_fields() -> None:
    batch = load("strands/1.68.0/default/tool_error.json")
    tool = next(s for s in batch.spans() if s.operation == "execute_tool")
    assert len(tool.trace_id) == 32 and len(tool.span_id) == 16
    assert tool.parent_span_id
    assert tool.kind == "SPAN_KIND_INTERNAL"
    assert tool.status.code == "STATUS_CODE_ERROR"
    assert tool.scope.name == "strands.telemetry.tracer"
    assert tool.resource.attributes["service.name"] == "fixture-agent"
    assert any(e.name == "exception" for e in tool.events)
    assert tool.end_time_unix_nano > tool.start_time_unix_nano


def test_value_types() -> None:
    values = {
        "s": "x",
        "b": True,
        "i": 3,
        "d": 2.5,
        "arr": ["a", "b"],
        "kv": {"k": 1},
        "bytes": b"\x00\x01",
    }
    for v in values.values():
        assert otlp_json.decode_value(otlp_json.encode_value(v)) == v
    assert otlp_json.encode_value(3) == {"intValue": "3"}
    assert otlp_json.encode_value(3.0) == {"doubleValue": 3.0}
    assert otlp_json.decode_value({}) is None


def _request(span: dict[str, object]) -> str:
    return json.dumps(
        {"resourceSpans": [{"scopeSpans": [{"scope": {"name": "t"}, "spans": [span]}]}]}
    )


def test_base64_ids_and_integer_enums_are_accepted() -> None:
    tid, sid = bytes(range(16)), bytes(range(8))
    batch = otlp_json.loads(
        _request(
            {
                "traceId": base64.b64encode(tid).decode(),
                "spanId": base64.b64encode(sid).decode(),
                "name": "x",
                "kind": 3,
                "status": {"code": 2},
            }
        )
    )
    (s,) = batch.spans()
    assert s.trace_id == tid.hex() and s.span_id == sid.hex()
    assert s.kind == "SPAN_KIND_CLIENT"
    assert s.status.code == "STATUS_CODE_ERROR"


def test_json_lines_are_merged(tmp_path: Path) -> None:
    lines = [
        _request({"traceId": "1" * 32, "spanId": "1" * 16, "name": "a"}),
        _request({"traceId": "2" * 32, "spanId": "2" * 16, "name": "b"}),
    ]
    p = tmp_path / "spans.jsonl"
    p.write_text("\n".join(lines) + "\n")
    assert [s.name for s in otlp_json.load(p).spans()] == ["a", "b"]


@pytest.mark.parametrize(
    "text", ["not json", "{}", '{"resourceSpans": [{"scopeSpans": [{"spans": [1]}]}]}']
)
def test_malformed_input_raises(text: str) -> None:
    with pytest.raises(otlp_json.OtlpJsonError):
        otlp_json.loads(text)


def test_end_order_puts_children_before_parents() -> None:
    batch = load("strands/1.68.0/default/multi_agent_graph.json")
    ordered = end_order(list(batch.spans()))
    position = {s.span_id: i for i, s in enumerate(ordered)}
    for s in ordered:
        if s.parent_span_id in position:
            assert position[s.span_id] < position[s.parent_span_id]
    assert ordered[-1].name == "invoke_graph"
