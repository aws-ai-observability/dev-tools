"""A-01: AgentCore correlation checks.

The traces are the captured Strands fixture with the resource attributes and the
``AgentCore.Runtime.Invoke`` parent that the AgentCore developer guide documents (see
processors/validator/agentcore.py).
"""

from __future__ import annotations

import pytest
from conftest import load

from agentic_observability_aws.core.model import Span, TraceBatch
from agentic_observability_aws.processors.validator import agentcore
from agentic_observability_aws.processors.validator.runner import validate

RUNTIME_RESOURCE = {
    "service.name": "travel_agent.DEFAULT",
    "cloud.platform": "aws_bedrock_agentcore",
    "cloud.provider": "aws",
    "cloud.region": "us-east-1",
    "cloud.resource_id": "arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/agent-x:DEFAULT",
    "aws.log.group.names": "/aws/bedrock-agentcore/runtimes/agent-x-DEFAULT",
}
INVOKE_ID = "1" * 16


def agent_trace(*, invoke: bool, parented: bool, session: bool = True) -> TraceBatch:
    batch = load("strands/1.68.0/default/single_agent_tool.json")
    spans = list(batch.spans())
    for s in spans:
        s.resource.attributes.clear()
        s.resource.attributes.update(RUNTIME_RESOURCE)
        if not session:
            s.attributes.pop("session.id", None)
    root = next(s for s in spans if s.is_root)
    if parented:
        root.parent_span_id = INVOKE_ID
    if invoke:
        batch.resource_spans[0].scope_spans[0].spans.append(
            Span(
                trace_id=root.trace_id,
                span_id=INVOKE_ID,
                name=agentcore.INVOKE_SPAN,
                kind="SPAN_KIND_SERVER",
                start_time_unix_nano=root.start_time_unix_nano - 10,
                end_time_unix_nano=root.end_time_unix_nano + 10,
                attributes={"aws.agentcore.runtime.version": "1"},
                resource=root.resource,
                scope=root.scope,
            )
        )
    return batch


def codes(batch: TraceBatch) -> set[str]:
    return {f.code for f in agentcore.run(batch)}


def test_well_correlated_runtime_trace_is_clean() -> None:
    assert codes(agent_trace(invoke=True, parented=True)) == set()
    assert codes(agent_trace(invoke=False, parented=True)) == set()  # invoke span not exported


def test_new_trace_inside_runtime_is_an_error() -> None:
    findings = agentcore.run(agent_trace(invoke=False, parented=False))
    (f,) = findings
    assert f.code == "AGENTCORE-TRACE-NOT-CONTINUED" and f.severity.value == "error"
    assert f.span_name.startswith("invoke_agent")


def test_agent_continues_another_context() -> None:
    batch = agent_trace(invoke=True, parented=True)
    root = next(s for s in batch.spans() if s.name.startswith("invoke_agent"))
    root.parent_span_id = "2" * 16
    assert codes(batch) == {"AGENTCORE-NOT-UNDER-INVOKE"}


def test_missing_session() -> None:
    assert codes(agent_trace(invoke=True, parented=True, session=False)) == {
        "AGENTCORE-SESSION-ID-MISSING"
    }


@pytest.mark.parametrize(
    ("resource", "expected"),
    [
        ({"cloud.platform": "aws_bedrock_agentcore"}, "runtime"),
        ({"aws.log.group.names": "/aws/bedrock-agentcore/runtimes/x"}, "external"),
        ({"aws.log.group.names": ["/aws/other", "/aws/bedrock-agentcore/runtimes/x"]}, "external"),
        ({"service.name": "x"}, None),
    ],
)
def test_hosting_detection(resource: dict[str, object], expected: str | None) -> None:
    from agentic_observability_aws.core.model import Resource

    assert agentcore.hosting(Resource(dict(resource))) == expected


def test_external_agent_without_service_name() -> None:
    batch = load("strands/1.68.0/default/single_agent_tool.json")
    for s in batch.spans():
        s.resource.attributes.clear()
        s.resource.attributes["aws.log.group.names"] = "/aws/bedrock-agentcore/runtimes/x"
    assert codes(batch) == {"AGENTCORE-SERVICE-NAME-MISSING"}


def test_non_agentcore_telemetry_is_ignored_and_runner_includes_checks() -> None:
    assert codes(load("strands/1.68.0/default/multi_agent_graph.json")) == set()
    findings = validate(agent_trace(invoke=False, parented=False))
    assert "AGENTCORE-TRACE-NOT-CONTINUED" in {f.code for f in findings}
