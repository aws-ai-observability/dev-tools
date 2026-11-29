"""B-05 error classification and A-02 failure taxonomy, on fixtures and synthetic spans."""

from __future__ import annotations

import pytest
from conftest import MODES, by_op, load

from agentic_observability_aws.core import attributes as A
from agentic_observability_aws.core.model import Event, Span, Status, TraceBatch
from agentic_observability_aws.processors.enricher import errors
from agentic_observability_aws.processors.normalizer.engine import Report
from agentic_observability_aws.processors.pipeline import Pipeline, PipelineConfig
from agentic_observability_aws.reliability.failure import taxonomy

TRACE = "a" * 32


def span(
    span_id: str,
    name: str,
    *,
    parent: str = "",
    op: str | None = None,
    end: int = 10,
    error: bool = False,
    **attrs: object,
) -> Span:
    a: dict[str, object] = dict(attrs)
    if op:
        a[A.OPERATION] = op
    return Span(
        trace_id=TRACE,
        span_id=span_id * 16 if len(span_id) == 1 else span_id,
        parent_span_id=parent * 16 if len(parent) == 1 else parent,
        name=name,
        start_time_unix_nano=1,
        end_time_unix_nano=end,
        attributes=a,
        status=Status("STATUS_CODE_ERROR" if error else "STATUS_CODE_UNSET"),
    )


def batch_of(*spans: Span) -> TraceBatch:
    from agentic_observability_aws.core.model import ResourceSpans, ScopeSpans

    return TraceBatch(
        [
            ResourceSpans(
                resource=spans[0].resource, scope_spans=[ScopeSpans(spans[0].scope, list(spans))]
            )
        ]
    )


def diagnose(*spans: Span) -> tuple[TraceBatch, Report]:
    report = Report()
    batch = Pipeline(PipelineConfig(redaction=None)).process_batch(batch_of(*spans), report)
    return batch, report


# --- B-05 -------------------------------------------------------------------------------------


def test_spec_loads_all_classes() -> None:
    names = [c.name for c in errors.load_error_classes().classes]
    assert names == [
        "guardrail_blocked",
        "throttling",
        "timeout",
        "access_denied",
        "validation",
        "service",
    ]


def test_throttled_fixture() -> None:
    (s,) = load("botocore/0.66b2/converse_throttled.json").spans()
    assert errors.error_types(s)[:2] == [
        "ThrottlingException",
        "botocore.errorfactory.ThrottlingException",
    ]
    assert errors.classify(s) == "throttling"


def test_guardrail_fixture_is_blocked_without_error_status() -> None:
    (s,) = load("botocore/0.66b2/converse_guardrail_intervened.json").spans()
    assert s.status.code != "STATUS_CODE_ERROR"
    assert errors.classify(s) == "guardrail_blocked"


@pytest.mark.parametrize(
    ("attrs", "events", "expected"),
    [
        ({"error.type": "ValidationException"}, [], "validation"),
        ({"error.type": "ModelTimeoutException"}, [], "timeout"),
        ({"error.type": "AccessDeniedException"}, [], "access_denied"),
        ({"error.type": "InternalServerException"}, [], "service"),
        ({}, [Event("exception", attributes={"exception.type": "ReadTimeoutError"})], "timeout"),
        ({"http.response.status_code": 503}, [], "service"),
        ({"http.status_code": "429"}, [], "throttling"),
        ({}, [Event("exception", attributes={"exception.type": "RuntimeError"})], "other"),
        ({A.GUARDRAIL_INTERVENED: True}, [], "guardrail_blocked"),
    ],
)
def test_classification_rules(attrs: dict[str, object], events: list[Event], expected: str) -> None:
    s = span("1", "x", error=A.GUARDRAIL_INTERVENED not in attrs, **attrs)
    s.events = events
    assert errors.classify(s) == expected


def test_successful_span_has_no_class() -> None:
    assert errors.classify(span("1", "ok", error=False)) is None


# --- A-02 on fixtures -------------------------------------------------------------------------


def run_fixture(name: str) -> tuple[TraceBatch, Report]:
    report = Report()
    batch = Pipeline().process_batch(load(name), report)
    return batch, report


def test_throttling_is_infrastructure() -> None:
    batch, report = run_fixture("botocore/0.66b2/converse_throttled.json")
    (d,) = report.diagnoses
    assert (d.category, d.confidence, d.outcome, d.error_class) == (
        "infrastructure",
        "high",
        "failed",
        "throttling",
    )
    (s,) = batch.spans()
    assert s.attributes[A.FAILURE_CATEGORY] == "infrastructure"
    assert s.attributes[A.ERROR_CLASS] == "throttling"


def test_guardrail_block_is_model_failure() -> None:
    _, report = run_fixture("botocore/0.66b2/converse_guardrail_intervened.json")
    (d,) = report.diagnoses
    assert (d.category, d.outcome) == ("model", "failed")


@pytest.mark.parametrize("mode", MODES)
def test_tool_error_recovered(mode: str) -> None:
    batch, report = run_fixture(f"strands/1.68.0/{mode}/tool_error.json")
    (d,) = report.diagnoses
    assert (d.category, d.confidence, d.outcome) == ("tool", "high", "recovered")
    tool = by_op(batch, "execute_tool")[0]
    assert d.span_id == tool.span_id
    root = next(s for s in batch.spans() if s.is_root)
    assert root.attributes[A.FAILURE_CATEGORY] == "tool"
    assert root.attributes[A.FAILURE_SPAN_ID] == tool.span_id


@pytest.mark.parametrize("mode", MODES)
def test_tool_loop_is_agent_failure_and_counts_all_calls(mode: str) -> None:
    _, report = run_fixture(f"strands/1.68.0/{mode}/tool_loop.json")
    (d,) = report.diagnoses
    assert d.category == "agent"
    assert "5 times" in d.evidence[-1].signal


@pytest.mark.parametrize(
    "fixture",
    ["strands/1.68.0/default/single_agent_tool.json", "botocore/0.66b2/converse_success.json"],
)
def test_healthy_traces_have_no_diagnosis(fixture: str) -> None:
    batch, report = run_fixture(fixture)
    assert report.diagnoses == []
    assert not any(A.FAILURE_CATEGORY in s.attributes for s in batch.spans())


def test_evidence_never_contains_content() -> None:
    _, report = run_fixture("strands/1.68.0/default/tool_error.json")
    blob = repr([d.to_dict() for d in report.diagnoses])
    assert "synthetic dependency unavailable" not in blob  # the exception message


# --- A-02 rules on synthetic traces -----------------------------------------------------------


def test_memory_failure_by_operation_and_rpc_method() -> None:
    root = span("r", "invoke_agent a", op="invoke_agent", end=100, error=True)
    mem = span("m", "search_memory", parent="r", op="search_memory", end=20, error=True)
    (d,) = diagnose(mem, root)[1].diagnoses
    assert (d.category, d.span_id) == ("memory", mem.span_id)
    rpc = span(
        "m",
        "BedrockAgentCore.RetrieveMemoryRecords",
        parent="r",
        end=20,
        error=True,
        **{"rpc.method": "RetrieveMemoryRecords"},
    )
    (d,) = diagnose(rpc, span("r", "invoke_agent a", op="invoke_agent", end=100))[1].diagnoses
    assert (d.category, d.outcome) == ("memory", "recovered")


def test_agent_only_failure_is_low_confidence() -> None:
    root = span("r", "invoke_agent a", op="invoke_agent", end=100, error=True)
    (d,) = diagnose(root)[1].diagnoses
    assert (d.category, d.confidence) == ("agent", "low")


def test_unclassified_failure_is_unknown() -> None:
    root = span("r", "something", end=100, error=True)
    (d,) = diagnose(root)[1].diagnoses
    assert (d.category, d.confidence, d.outcome) == ("unknown", "low", "failed")


def test_earliest_failure_wins_and_mixed_signals_lower_confidence() -> None:
    root = span("r", "invoke_agent a", op="invoke_agent", end=100, error=True)
    throttled = span(
        "c",
        "chat m",
        parent="r",
        op="chat",
        end=30,
        error=True,
        **{"error.type": "ThrottlingException"},
    )
    tool = span("t", "execute_tool x", parent="r", op="execute_tool", end=50, error=True)
    (d,) = diagnose(throttled, tool, root)[1].diagnoses
    assert (d.category, d.confidence, d.span_id) == ("infrastructure", "medium", throttled.span_id)


def test_truncated_model_output_is_model_evidence() -> None:
    root = span("r", "invoke_agent a", op="invoke_agent", end=100, error=True)
    chat = span("c", "chat m", parent="r", op="chat", end=30, **{A.FINISH_REASONS: ["max_tokens"]})
    (d,) = diagnose(chat, root)[1].diagnoses
    assert (d.category, d.confidence) == ("model", "high")
    assert d.evidence[0].signal == "finish reason max_tokens"


def test_streaming_gives_the_same_diagnosis() -> None:
    offline = run_fixture("strands/1.68.0/default/tool_error.json")[1].diagnoses
    from agentic_observability_aws.core.model import end_order

    pipeline = Pipeline()
    report = Report()
    for s in end_order(list(load("strands/1.68.0/default/tool_error.json").spans())):
        pipeline.process_span(s, report)
    assert [d.to_dict() for d in report.diagnoses] == [d.to_dict() for d in offline]


def test_taxonomy_spec_requires_all_categories() -> None:
    with pytest.raises(ValueError, match="missing categories"):
        taxonomy.parse_taxonomy({"schema_version": 1, "categories": {"tool": {}}})
    assert taxonomy.load_taxonomy().id == "failure-taxonomy@1"


def test_classification_can_be_disabled() -> None:
    report = Report()
    batch = Pipeline(
        PipelineConfig(classify_errors=False, failure_taxonomy=False, redaction=None)
    ).process_batch(load("botocore/0.66b2/converse_throttled.json"), report)
    (s,) = batch.spans()
    assert A.ERROR_CLASS not in s.attributes and report.diagnoses == []
