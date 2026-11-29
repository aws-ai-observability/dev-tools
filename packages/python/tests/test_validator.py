"""V-04 cross-span, V-05 omni profile and V-06 content-exposure checks."""

from __future__ import annotations

import copy

import pytest
from conftest import ALL_FIXTURES, FIXTURE_NOW_NS, MODES, by_op, load, one

from agentic_observability_aws.core.findings import Severity
from agentic_observability_aws.core.model import Span, TraceBatch
from agentic_observability_aws.processors.pipeline import Pipeline
from agentic_observability_aws.processors.validator import content, cross_span, omni
from agentic_observability_aws.processors.validator.runner import ValidationOptions, validate

OMNI = ValidationOptions(profile="omni", now_ns=FIXTURE_NOW_NS, env={})


def codes(findings: list) -> set[str]:  # type: ignore[type-arg]
    return {f.code for f in findings}


# --- acceptance: normalized fixtures are clean ------------------------------------------------


@pytest.mark.parametrize("fixture", ALL_FIXTURES)
def test_normalized_fixtures_have_no_errors_or_warnings_in_omni_profile(fixture: str) -> None:
    batch = Pipeline().process_batch(load(fixture))
    bad = [f for f in validate(batch, OMNI) if f.severity is not Severity.INFO]
    # tool_loop: the loop is real, and the argument fingerprint (V-16) survives redaction.
    if fixture.startswith("botocore/"):  # standalone Bedrock calls carry no session at all
        assert codes(bad) == {"OMNI-ROOT-SESSION-MISSING"}
    elif fixture.endswith("tool_loop.json"):
        assert codes(bad) == {"TOOL-REPEATED-IDENTICAL-CALL"}
    else:
        assert bad == [], [f.to_dict() for f in bad]


# --- V-04 ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("mode", MODES)
def test_raw_strands_findings(mode: str) -> None:
    found = codes(validate(load(f"strands/1.68.0/{mode}/multi_agent_graph.json")))
    assert {
        "GENAI-USAGE-DOUBLE-COUNT",
        "SESSION-ROOT-MISSING",
        "GENAI-PROVIDER-IS-FRAMEWORK",
        "GENAI-MODEL-SPAN-NOT-CLIENT",
        "CONTENT-EVENT-PRESENT",
    } <= found


@pytest.mark.parametrize("mode", MODES)
def test_repeated_identical_tool_calls(mode: str) -> None:
    findings = [
        f
        for f in cross_span.run(load(f"strands/1.68.0/{mode}/tool_loop.json"))
        if f.code == "TOOL-REPEATED-IDENTICAL-CALL"
    ]
    (f,) = findings
    assert f.context["count"] == 5 and f.context["tool"] == "lookup_order_status"
    assert "A-100" not in repr(f.to_dict())  # arguments are hashed, never shown


def test_single_tool_call_is_not_repeated() -> None:
    assert "TOOL-REPEATED-IDENTICAL-CALL" not in codes(
        cross_span.run(load("strands/1.68.0/default/single_agent_tool.json"))
    )


def _graph() -> TraceBatch:
    return load("strands/1.68.0/default/multi_agent_graph.json")


def test_duplicate_and_invalid_ids() -> None:
    batch = _graph()
    spans = batch.resource_spans[0].scope_spans[0].spans
    spans.append(copy.deepcopy(spans[0]))
    spans[1].trace_id = "xyz"
    spans[2].span_id = "0" * 16
    found = codes(cross_span.check_ids(batch))
    assert found == {"SPAN-ID-DUPLICATE", "TRACE-ID-INVALID", "SPAN-ID-INVALID"}


def test_timestamps() -> None:
    batch = _graph()
    spans = list(batch.spans())
    spans[0].end_time_unix_nano = spans[0].start_time_unix_nano - 1
    spans[1].start_time_unix_nano = 0
    found = cross_span.check_timestamps(batch)
    assert codes(found) == {"TIMESTAMP-END-BEFORE-START", "TIMESTAMP-MISSING"}


def test_lost_parent_is_reported_but_remote_parent_is_not() -> None:
    batch = _graph()
    assert "TRACE-PARENT-MISSING" not in codes(cross_span.run(batch))
    # A single local root with a remote parent (e.g. AgentCore.Runtime.Invoke) is normal.
    one(batch, "invoke_graph").parent_span_id = "f" * 16
    assert "TRACE-PARENT-MISSING" not in codes(cross_span.run(batch))
    # Drop a middle span: its children now dangle next to the root.
    spans = batch.resource_spans[0].scope_spans[0].spans
    spans.remove(next(s for s in spans if s.name == "invoke_agent research_agent"))
    lost = [f for f in cross_span.run(batch) if f.code == "TRACE-PARENT-MISSING"]
    assert lost


# --- V-05 ---------------------------------------------------------------------------------------


def test_omni_root_session_and_window() -> None:
    batch = _graph()
    found = omni.run(batch, now_ns=FIXTURE_NOW_NS, env={})
    assert codes(found) == {"OMNI-ROOT-SESSION-MISSING"}
    hour = 3600 * 10**9
    first = min(s.start_time_unix_nano for s in batch.spans())
    last = max(s.end_time_unix_nano for s in batch.spans())
    too_old = omni.run(batch, now_ns=last + 14 * 24 * hour + hour, env={})
    assert "OMNI-TIMESTAMP-OUT-OF-WINDOW" in codes(too_old)
    too_new = omni.run(batch, now_ns=first - 3 * hour, env={})
    assert "OMNI-TIMESTAMP-OUT-OF-WINDOW" in codes(too_new)
    edge = omni.run(batch, now_ns=first - hour, env={})  # within the 2-hour future allowance
    assert "OMNI-TIMESTAMP-OUT-OF-WINDOW" not in codes(edge)


def test_omni_size_limits() -> None:
    batch = load("botocore/0.66b2/converse_success.json")
    (s,) = batch.spans()
    s.attributes["app.big"] = "x" * (omni.MAX_SPAN_BYTES + 1)
    batch.resource_spans[0].resource.attributes["app.res"] = "y" * omni.MAX_RESOURCE_SCOPE_BYTES
    found = codes(omni.run(batch, now_ns=FIXTURE_NOW_NS, env={}))
    assert {"OMNI-SPAN-TOO-LARGE", "OMNI-RESOURCE-SCOPE-TOO-LARGE"} <= found


def test_omni_request_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(omni, "MAX_SPANS_PER_REQUEST", 3)
    monkeypatch.setattr(omni, "MAX_REQUEST_BYTES", 1000)
    found = codes(omni.run(_graph(), now_ns=FIXTURE_NOW_NS, env={}))
    assert {"OMNI-REQUEST-TOO-MANY-SPANS", "OMNI-REQUEST-TOO-LARGE"} <= found


@pytest.mark.parametrize(
    ("env", "flagged"),
    [
        ({"OTEL_EXPORTER_OTLP_PROTOCOL": "grpc"}, True),
        (
            {
                "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL": "http/protobuf",
                "OTEL_EXPORTER_OTLP_PROTOCOL": "grpc",
            },
            False,
        ),
        ({"OTEL_EXPORTER_OTLP_PROTOCOL": "http/json"}, False),
        ({}, False),
    ],
)
def test_omni_protocol(env: dict[str, str], flagged: bool) -> None:
    assert bool(omni.check_protocol(env)) is flagged


# --- V-06 ---------------------------------------------------------------------------------------


def test_content_attributes_in_latest_mode() -> None:
    tool = by_op(
        load("strands/1.68.0/gen_ai_latest_experimental/single_agent_tool.json"), "execute_tool"
    )[0]
    (f,) = [f for f in content.check_span(tool) if f.code == "CONTENT-ATTRIBUTE-PRESENT"]
    assert f.context["attributes"] == ["gen_ai.tool.call.arguments", "gen_ai.tool.call.result"]


def test_sensitive_values_are_located_but_never_echoed() -> None:
    secret = "AKIA" + "IOSFODNN7EXAMPLE"
    s = Span("1" * 32, "2" * 16, "s", attributes={"app.cfg": f"key {secret}"})
    (f,) = content.check_span(s)
    assert f.code == "SENSITIVE-VALUE-DETECTED" and f.severity is Severity.ERROR
    assert f.context == {"location": "attribute app.cfg", "detector": "aws_access_key_id"}
    assert secret not in repr(f.to_dict())


def test_validate_rejects_unknown_profile() -> None:
    with pytest.raises(ValueError, match="unknown profile"):
        validate(_graph(), ValidationOptions(profile="nope"))
