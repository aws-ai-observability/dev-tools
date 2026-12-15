"""V-03 rule engine and V-11 session enrichment, on the captured fixtures."""

from __future__ import annotations

import copy

import pytest
from conftest import ALL_FIXTURES, MODES, by_op, load, one

from agentic_observability_aws.core import otlp_json
from agentic_observability_aws.core.model import Scope, Span, TraceBatch
from agentic_observability_aws.processors.normalizer.engine import Report, RuleEngine, TraceState
from agentic_observability_aws.processors.normalizer.mapping import load_mapping
from agentic_observability_aws.processors.pipeline import Pipeline, PipelineConfig

NORMALIZE_ONLY = PipelineConfig(enrich_session=False, redaction=None)


def normalize(name: str, config: PipelineConfig = NORMALIZE_ONLY) -> tuple[TraceBatch, Report]:
    report = Report()
    batch = Pipeline(config).process_batch(load(name), report)
    return batch, report


@pytest.mark.parametrize("fixture", ALL_FIXTURES)
@pytest.mark.parametrize("config", [NORMALIZE_ONLY, PipelineConfig()], ids=["normalize", "full"])
def test_rules_are_idempotent(fixture: str, config: PipelineConfig) -> None:
    once, _ = normalize(fixture, config)
    snapshot = otlp_json.to_dict(once)
    report = Report()
    Pipeline(config).process_batch(once, report)
    assert otlp_json.to_dict(once) == snapshot
    assert report.changes == []


@pytest.mark.parametrize("fixture", ALL_FIXTURES)
def test_no_deprecated_or_framework_names_survive(fixture: str) -> None:
    batch, _ = normalize(fixture)
    for s in batch.spans():
        assert "gen_ai.system" not in s.attributes
        assert "gen_ai.usage.prompt_tokens" not in s.attributes
        assert "gen_ai.usage.completion_tokens" not in s.attributes
        assert "gen_ai.usage.cache_creation.input_tokens" not in s.attributes
        assert "gen_ai.usage.cache_read_input_tokens" not in s.attributes
        assert s.attributes.get("gen_ai.provider.name") != "strands-agents"


def test_botocore_system_becomes_provider_name() -> None:
    batch, report = normalize("botocore/0.66b2/converse_success.json")
    (s,) = batch.spans()
    assert s.attributes["gen_ai.provider.name"] == "aws.bedrock"
    assert [c.rule for c in report.changes] == ["rename-gen-ai-system"]


@pytest.mark.parametrize("fixture", ["apply_guardrail.json", "retrieve.json"])
def test_rpc_only_botocore_spans_are_untouched(fixture: str) -> None:
    before = load(f"botocore/0.66b2/{fixture}")
    after, report = normalize(f"botocore/0.66b2/{fixture}")
    assert otlp_json.to_dict(after) == otlp_json.to_dict(before)
    assert report.changes == []


@pytest.mark.parametrize("mode", MODES)
def test_agent_usage_is_rolled_up_not_lost(mode: str) -> None:
    batch, _ = normalize(f"strands/1.68.0/{mode}/single_agent_tool.json")
    agent = by_op(batch, "invoke_agent")[0]
    assert not [k for k in agent.attributes if k.startswith("gen_ai.usage.")]
    assert agent.attributes["agentic_observability_aws.rollup.usage.input_tokens"] == 470
    assert agent.attributes["agentic_observability_aws.rollup.usage.cache_write.input_tokens"] == 0
    # Model spans keep their usage, so summing gen_ai.usage.* over all spans is now correct.
    total = sum(s.attributes.get("gen_ai.usage.input_tokens", 0) for s in batch.spans())
    assert total == 470


@pytest.mark.parametrize("mode", MODES)
def test_framework_provider_removed_when_model_unknown(mode: str) -> None:
    batch, report = normalize(f"strands/1.68.0/{mode}/single_agent_tool.json")
    for s in batch.spans():
        assert "gen_ai.provider.name" not in s.attributes
    unknown = [f for f in report.findings if f.code == "GENAI-PROVIDER-UNKNOWN"]
    assert {f.span_id for f in unknown} == {s.span_id for s in by_op(batch, "chat")}


def _strands_chat(model: str) -> TraceBatch:
    batch = load("strands/1.68.0/gen_ai_latest_experimental/single_agent_tool.json")
    for s in by_op(batch, "chat"):
        s.attributes["gen_ai.request.model"] = model
    return batch


@pytest.mark.parametrize(
    "model",
    [
        "anthropic.claude-sonnet-4-v1:0",
        "us.anthropic.claude-sonnet-4-v1:0",
        "global.amazon.nova-pro-v1:0",
        "arn:aws:bedrock:us-east-1:123456789012:inference-profile/us.meta.llama3",
    ],
)
def test_bedrock_model_ids_derive_provider(model: str) -> None:
    batch = Pipeline(NORMALIZE_ONLY).process_batch(_strands_chat(model))
    for s in by_op(batch, "chat"):
        assert s.attributes["gen_ai.provider.name"] == "aws.bedrock"
    assert "gen_ai.provider.name" not in by_op(batch, "invoke_agent")[0].attributes


def test_child_provider_wins_over_model_id() -> None:
    batch = _strands_chat("scripted.fixture-model-v1")
    chat = by_op(batch, "chat")[0]
    child = Span(
        trace_id=chat.trace_id,
        span_id="ab" * 8,
        parent_span_id=chat.span_id,
        name="chat child",
        kind="SPAN_KIND_CLIENT",
        start_time_unix_nano=chat.start_time_unix_nano + 1,
        end_time_unix_nano=chat.end_time_unix_nano - 1,
        attributes={"gen_ai.operation.name": "chat", "gen_ai.system": "openai"},
        scope=Scope(
            name="opentelemetry.instrumentation.botocore.bedrock-runtime", version="0.66b2"
        ),
    )
    batch.resource_spans[0].scope_spans[0].spans.append(child)
    report = Report()
    Pipeline(NORMALIZE_ONLY).process_batch(batch, report)
    assert chat.attributes["gen_ai.provider.name"] == "openai"
    assert any(c.detail.get("via") == "child_provider" for c in report.changes)


def test_unverified_source_version_is_reported_once() -> None:
    batch = load("botocore/0.66b2/converse_success.json")
    extra = copy.deepcopy(batch)
    for s in [*batch.spans(), *extra.spans()]:
        s.scope.version = "0.70b0"
    batch.resource_spans += extra.resource_spans
    report = Report()
    engine = RuleEngine(load_mapping())
    for s in batch.spans():
        engine.apply(s, TraceState(), report)
    codes = [f.code for f in report.findings]
    assert codes == ["MAPPING-VERSION-UNVERIFIED"]
    assert all(s.attributes["gen_ai.provider.name"] == "aws.bedrock" for s in batch.spans())


def test_unknown_sources_are_left_alone() -> None:
    batch = load("botocore/0.66b2/converse_success.json")
    (s,) = batch.spans()
    s.scope.name = "my.own.instrumentation"
    Pipeline(NORMALIZE_ONLY).process_batch(batch)
    assert s.attributes["gen_ai.system"] == "aws.bedrock"


def test_rename_conflict_keeps_target() -> None:
    batch = load("botocore/0.66b2/converse_success.json")
    (s,) = batch.spans()
    s.attributes["gen_ai.provider.name"] = "already-set"
    report = Report()
    Pipeline(NORMALIZE_ONLY).process_batch(batch, report)
    assert s.attributes["gen_ai.provider.name"] == "already-set"
    assert "gen_ai.system" not in s.attributes
    assert report.changes[0].detail["conflict"].startswith("keep_target")


# --- V-11 session.id enrichment ---------------------------------------------------------------


@pytest.mark.parametrize("mode", MODES)
def test_graph_root_gets_session_id(mode: str) -> None:
    batch, report = normalize(
        f"strands/1.68.0/{mode}/multi_agent_graph.json", PipelineConfig(redaction=None)
    )
    assert one(batch, "invoke_graph").attributes["session.id"] == "synthetic-session-0001"
    assert [c.span_name for c in report.changes if c.rule == "enrich-root-session-id"] == [
        "invoke_graph"
    ]


def test_enrichment_is_noop_without_any_session() -> None:
    batch = load("strands/1.68.0/default/multi_agent_graph.json")
    for s in batch.spans():
        s.attributes.pop("session.id", None)
    report = Report()
    Pipeline(PipelineConfig(redaction=None)).process_batch(batch, report)
    assert not [c for c in report.changes if c.rule == "enrich-root-session-id"]


def test_streaming_matches_offline() -> None:
    """Spans fed one by one in end order give the same result as the offline batch path."""
    offline, _ = normalize("strands/1.68.0/default/multi_agent_graph.json", PipelineConfig())
    streamed = load("strands/1.68.0/default/multi_agent_graph.json")
    from agentic_observability_aws.core.model import end_order

    pipeline = Pipeline(PipelineConfig())
    for s in end_order(list(streamed.spans())):
        pipeline.process_span(s)
    assert otlp_json.to_dict(streamed) == otlp_json.to_dict(offline)
    assert len(pipeline.states) == 0  # state released when the root ended


@pytest.mark.parametrize("capacity", [0, -1, True, 1.5, float("inf"), float("nan")])
def test_trace_state_requires_bounded_capacity(capacity: int) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        Pipeline(PipelineConfig(max_traces=capacity))
