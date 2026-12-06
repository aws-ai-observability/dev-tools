"""Completed-trace rules: captured contracts plus synthetic edge cases (no AWS)."""

from __future__ import annotations

import copy
import json

import pytest
from conftest import ALL_FIXTURES, MODES, load
from typer.testing import CliRunner

from agentic_observability_aws import (
    BehaviorOptions,
    Pipeline,
    analyze_behavior,
    annotate_behavior,
    profile_trace,
    reconstruct_trace,
)
from agentic_observability_aws.cli.main import app
from agentic_observability_aws.core.model import (
    Link,
    Resource,
    ResourceSpans,
    Scope,
    ScopeSpans,
    Span,
    Status,
    TraceBatch,
)
from agentic_observability_aws.observability.behavior import BEHAVIOR_FLAG


def span(
    i: int,
    start: int = 1,
    end: int = 100,
    parent: int = 0,
    op: str = "execute_tool",
    error: bool = False,
    **attrs: object,
) -> Span:
    return Span(
        trace_id="a" * 32,
        span_id=f"{i:016x}",
        parent_span_id=f"{parent:016x}" if parent else "",
        name="SECRET span name",
        start_time_unix_nano=start,
        end_time_unix_nano=end,
        attributes={
            "gen_ai.operation.name": op,
            "gen_ai.tool.name": "tool",
            "gen_ai.tool.call.arguments": "SECRET payload",
            **attrs,
        },
        status=Status("STATUS_CODE_ERROR" if error else "STATUS_CODE_UNSET"),
    )


def batch(*spans: Span) -> TraceBatch:
    return TraceBatch([ResourceSpans(Resource(), [ScopeSpans(Scope(), list(spans))])])


def row(*spans: Span, options: BehaviorOptions | None = None) -> dict:
    return analyze_behavior(batch(*spans), options)["traces"][0]


def codes(r: dict) -> set[str]:
    return {f["code"] for f in r["findings"]}


@pytest.mark.parametrize("mode", MODES)
def test_fixture_loop_before_and_after_redaction(mode: str) -> None:
    original = load(f"strands/1.68.0/{mode}/tool_loop.json")
    before = analyze_behavior(original)
    after = analyze_behavior(Pipeline().process_batch(copy.deepcopy(original)))
    assert before == after
    assert {"BEHAVIOR-TOOL-LOOP", "BEHAVIOR-STAGNATION"} <= codes(before["traces"][0])
    assert "SECRET" not in json.dumps(before)


@pytest.mark.parametrize("name", ALL_FIXTURES)
def test_fixture_analysis_is_deterministic_pure_and_order_independent(name: str) -> None:
    original = load(name)
    saved = copy.deepcopy(original)
    first = analyze_behavior(original)
    reordered = batch(*reversed(list(original.spans())))
    assert first == analyze_behavior(reordered)
    assert first == analyze_behavior(original)
    from agentic_observability_aws.core.otlp_json import dumps

    assert dumps(original) == dumps(saved)


@pytest.mark.parametrize("name", ["single_agent_tool", "tool_error", "multi_agent_graph"])
def test_healthy_or_recovered_fixtures_do_not_claim_behavior_failure(name: str) -> None:
    assert not analyze_behavior(load(f"strands/1.68.0/default/{name}.json"))["traces"][0][
        "findings"
    ]


def test_parallel_work_is_not_a_loop_and_boundary_does_not_overlap() -> None:
    r = row(*(span(i, 1, 100) for i in range(1, 9)))
    assert codes(r) == {"BEHAVIOR-FAN-OUT"}
    assert r["profile"]["peak_concurrency"] == 8
    assert profile_trace([span(1, 1, 5), span(2, 5, 10)])["peak_concurrency"] == 1


def test_retry_evidence_needs_failed_sequential_attempts() -> None:
    calls = [span(i, i * 10, i * 10 + 5, error=i < 3) for i in range(1, 4)]
    assert "BEHAVIOR-RETRY-AMPLIFICATION" in codes(row(*calls))
    calls[0].status = Status()
    assert "BEHAVIOR-RETRY-AMPLIFICATION" not in codes(row(*calls))
    calls[0].status = Status("STATUS_CODE_ERROR")
    calls[1].start_time_unix_nano = calls[0].start_time_unix_nano
    assert "BEHAVIOR-RETRY-AMPLIFICATION" not in codes(row(*calls))


def test_cycle_sequence_and_no_arguments_no_loop() -> None:
    calls = [span(i, i * 10, i * 10 + 5, **{"gen_ai.tool.name": str(i % 2)}) for i in range(1, 7)]
    r = row(*calls)
    loop = next(f for f in r["findings"] if f["code"] == "BEHAVIOR-TOOL-LOOP")
    assert loop["context"]["period"] == 2
    assert "BEHAVIOR-STAGNATION" not in codes(r)
    for s in calls:
        del s.attributes["gen_ai.tool.call.arguments"]
    assert "BEHAVIOR-TOOL-LOOP" not in codes(row(*calls))


def test_sibling_scoping_and_cross_trace_ids() -> None:
    calls = [span(i, i * 10, i * 10 + 5, parent=i + 100) for i in range(1, 4)]
    assert not row(*calls)["findings"]
    calls[0].trace_id = "b" * 32
    assert len(analyze_behavior(batch(*calls))["traces"]) == 2


def test_tool_amplification_and_timeout_slow_span() -> None:
    calls = [span(i, i * 10, i * 10 + 5, **{"gen_ai.tool.name": str(i)}) for i in range(1, 11)]
    model = span(20, op="chat", **{"gen_ai.request.model": "model"})
    assert "BEHAVIOR-TOOL-AMPLIFICATION" in codes(row(*calls, model))
    timeout = span(21, error=True, **{"error.type": "ModelTimeoutException"})
    assert "BEHAVIOR-TIMEOUT" in codes(row(timeout))
    assert "BEHAVIOR-SLOW-SPAN" in codes(row(span(22, 1, 30_000_000_001)))


def test_concurrency_profile_clips_children_and_counts_union() -> None:
    parent = span(1, 10, 110, op="invoke_agent")
    a, b = span(2, 20, 80, parent=1), span(3, 50, 100, parent=1)
    p = profile_trace([parent, a, b])
    assert (p["wall_ns"], p["work_ns"], p["active_ns"], p["uncovered_ns"]) == (100, 110, 80, 20)
    assert p["timeline"][0]["self_ns"] == 20
    a.start_time_unix_nano = 1
    assert profile_trace([parent, a])["timeline"][1]["self_ns"] == 30
    assert reconstruct_trace([parent, a])["outside_parent_span_ids"] == [a.span_id]


def test_reconstruction_cycles_duplicates_remote_parent_and_links() -> None:
    a, b = span(1, parent=2), span(2, parent=1)
    a.links = [Link("b" * 32, "3" * 16)]
    g = reconstruct_trace([b, a, a])
    assert g["cycles"] == [[a.span_id, b.span_id]]
    assert g["duplicate_span_ids"] == [a.span_id]
    assert not row(a, b)["rules_evaluated"]
    assert not row(a, a)["rules_evaluated"]
    assert g["links"][0] == [a.span_id, "b" * 32, "3" * 16]
    remote = reconstruct_trace([span(4, parent=500)])
    assert remote["structure_valid"] and remote["missing_parent_span_ids"]


def test_invalid_and_zero_duration_and_empty() -> None:
    assert analyze_behavior(TraceBatch())["traces"] == []
    assert profile_trace([])["wall_ns"] == 0
    for s in [span(1, 0, 10), span(1, 10, 1)]:
        assert not row(s)["rules_evaluated"]
        assert row(s)["profile"]["invalid_time_span_ids"]
    assert row(span(1, 10, 10))["profile"]["peak_concurrency"] == 0


def test_report_does_not_disclose_content_names_or_fingerprints() -> None:
    r = row(*(span(i, i * 10, i * 10 + 5) for i in range(1, 4)))
    text = json.dumps(r)
    assert "SECRET" not in text and "fingerprint" not in text


@pytest.mark.parametrize(
    "kwargs",
    [
        {"repeat_threshold": 1},
        {"retry_threshold": True},
        {"fan_out_threshold": 2.5},
        {"slow_span_ms": float("nan")},
        {"tools_per_model_threshold": 0},
    ],
)
def test_invalid_thresholds(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        BehaviorOptions(**kwargs)


def test_explicit_annotation_and_cli() -> None:
    b = batch(*(span(i, i * 10, i * 10 + 5) for i in range(1, 4)))
    annotate_behavior(b)
    assert all(s.attributes[BEHAVIOR_FLAG] for s in b.spans())
    annotate_behavior(b, BehaviorOptions(repeat_threshold=4))
    assert not any(s.attributes[BEHAVIOR_FLAG] for s in b.spans())
    from conftest import FIXTURES

    path = str(FIXTURES / "strands/1.68.0/default/tool_loop.json")
    runner = CliRunner()
    result = runner.invoke(app, ["telemetry", "analyze", path, "--format", "json", "--strict"])
    assert result.exit_code == 1
    assert json.loads(result.stdout)["schema_version"] == "1.0"
    assert (
        runner.invoke(app, ["telemetry", "analyze", path, "--repeat-threshold", "1"]).exit_code == 2
    )


def test_cli_writes_redacted_sampling_annotation(tmp_path) -> None:
    from conftest import FIXTURES

    from agentic_observability_aws import load_otlp_json

    path = str(FIXTURES / "strands/1.68.0/default/tool_loop.json")
    out = tmp_path / "annotated.json"
    result = CliRunner().invoke(app, ["telemetry", "analyze", path, "--annotated-output", str(out)])
    assert result.exit_code == 0, result.output
    annotated = load_otlp_json(out)
    assert next(s for s in annotated.spans() if s.is_root).attributes[BEHAVIOR_FLAG]
    assert all("gen_ai.tool.call.arguments" not in s.attributes for s in annotated.spans())
    assert not any(e.name == "gen_ai.tool.message" for s in annotated.spans() for e in s.events)


def test_parallel_prefix_does_not_hide_a_sequential_loop() -> None:
    calls = [span(1, 1, 100), span(2, 2, 3)] + [span(i, i * 10, i * 10 + 5) for i in range(3, 6)]
    assert "BEHAVIOR-TOOL-LOOP" in codes(row(*calls))


def test_large_parallel_group_and_deep_reconstruction() -> None:
    calls = [span(i) for i in range(1, 3001)]
    assert codes(row(*calls)) == {"BEHAVIOR-FAN-OUT"}
    for i, s in enumerate(calls[1:], 1):
        s.parent_span_id = calls[i - 1].span_id
    assert reconstruct_trace(calls)["structure_valid"]
