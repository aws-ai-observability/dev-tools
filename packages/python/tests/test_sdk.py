"""V-09: in-process exporter wrapper and configure() on an existing TracerProvider (ADR-0002)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest
from conftest import STRANDS_FIXTURES, load
from opentelemetry import trace as trace_api
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import agentic_observability_aws as aoa
from agentic_observability_aws.core import otlp_json
from agentic_observability_aws.core.model import end_order
from agentic_observability_aws.core.sdk_bridge import from_readable, to_readable
from agentic_observability_aws.exporters.reconciling import ReconcilingSpanExporter
from agentic_observability_aws.processors.pipeline import Pipeline, PipelineConfig

STRANDS_SCOPE = "strands.telemetry.tracer"


def _provider(
    processor_cls: type = SimpleSpanProcessor,
) -> tuple[TracerProvider, InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(processor_cls(exporter))
    return provider, exporter


def _strands_turn(provider: TracerProvider) -> None:
    """A Strands-shaped agent turn: agent → cycle → chat (+ tool), emitted through the real SDK."""
    tracer = provider.get_tracer(STRANDS_SCOPE)
    with tracer.start_as_current_span(
        "invoke_agent support_agent",
        attributes={
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.provider.name": "strands-agents",
            "gen_ai.agent.name": "support_agent",
            "session.id": "s-1",
            "gen_ai.usage.input_tokens": 30,
            "gen_ai.usage.cache_creation.input_tokens": 0,
        },
    ):
        with tracer.start_as_current_span(
            "execute_event_loop_cycle",
            attributes={"gen_ai.operation.name": "execute_event_loop_cycle"},
        ):
            with tracer.start_as_current_span(
                "chat",
                attributes={
                    "gen_ai.operation.name": "chat",
                    "gen_ai.provider.name": "strands-agents",
                    "gen_ai.request.model": "us.anthropic.claude-sonnet-4-v1:0",
                    "gen_ai.usage.input_tokens": 30,
                    "gen_ai.usage.prompt_tokens": 30,
                },
            ) as chat:
                chat.add_event(
                    "gen_ai.client.inference.operation.details",
                    {"gen_ai.input.messages": '[{"role": "user", "content": "hi"}]'},
                )
            with tracer.start_as_current_span(
                "execute_tool lookup",
                attributes={
                    "gen_ai.operation.name": "execute_tool",
                    "gen_ai.tool.name": "lookup",
                    "gen_ai.tool.call.arguments": '{"order": "A-1"}',
                },
            ):
                pass


def _by_name(spans: Sequence[ReadableSpan]) -> dict[str, ReadableSpan]:
    return {s.name: s for s in spans}


@pytest.mark.parametrize("processor_cls", [SimpleSpanProcessor, BatchSpanProcessor])
def test_configure_wraps_existing_provider(processor_cls: type) -> None:
    provider, memory = _provider(processor_cls)
    result = aoa.configure(tracer_provider=provider)
    assert result.wrapped == [f"{InMemorySpanExporter.__module__}.InMemorySpanExporter"]
    assert not result.created_provider and not result.not_wrapped

    _strands_turn(provider)
    provider.force_flush()
    spans = _by_name(memory.get_finished_spans())
    chat, agent, tool = (
        spans["chat"],
        spans["invoke_agent support_agent"],
        spans["execute_tool lookup"],
    )

    assert chat.attributes["gen_ai.provider.name"] == "aws.bedrock"
    assert "gen_ai.usage.prompt_tokens" not in chat.attributes
    assert chat.events == ()  # content event removed
    assert "gen_ai.tool.call.arguments" not in tool.attributes
    assert "gen_ai.provider.name" not in agent.attributes
    # SimpleSpanProcessor exports one span per call: rollup relies on state across exports.
    assert "gen_ai.usage.input_tokens" not in agent.attributes
    assert agent.attributes["agentic_observability_aws.rollup.usage.input_tokens"] == 30
    assert agent.attributes["agentic_observability_aws.rollup.usage.cache_write.input_tokens"] == 0
    # Identity and parentage are untouched.
    assert spans["execute_event_loop_cycle"].parent.span_id == agent.context.span_id
    assert chat.parent.span_id == spans["execute_event_loop_cycle"].context.span_id


def test_configure_is_idempotent_and_reports_unknown_processors() -> None:
    class Custom(SpanProcessor):
        pass

    provider, _ = _provider()
    provider.add_span_processor(Custom())
    aoa.configure(tracer_provider=provider)
    again = aoa.configure(tracer_provider=provider)
    assert again.wrapped == [] and len(again.already_wrapped) == 1
    assert again.not_wrapped == [f"{__name__}.{Custom.__qualname__}"]


def test_configure_redaction_can_be_disabled() -> None:
    provider, memory = _provider()
    aoa.configure(tracer_provider=provider, redaction=None)
    _strands_turn(provider)
    tool = _by_name(memory.get_finished_spans())["execute_tool lookup"]
    assert tool.attributes["gen_ai.tool.call.arguments"] == '{"order": "A-1"}'


def test_configure_without_sdk_provider() -> None:
    proxy: Any = trace_api.ProxyTracerProvider()
    with pytest.raises(aoa.ConfigurationError, match="no OpenTelemetry SDK TracerProvider"):
        aoa.configure(tracer_provider=proxy)


def test_configure_creates_provider_only_with_explicit_exporter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    installed: list[object] = []
    monkeypatch.setattr(trace_api, "set_tracer_provider", installed.append)
    proxy: Any = trace_api.ProxyTracerProvider()
    memory = InMemorySpanExporter()
    result = aoa.configure(tracer_provider=proxy, exporter=memory)
    assert result.created_provider
    (provider,) = installed
    assert isinstance(provider, TracerProvider)
    _strands_turn(provider)
    provider.force_flush()
    assert len(memory.get_finished_spans()) == 4


class _Exploding(Pipeline):
    def process_span(self, span: Any, report: Any = None) -> None:
        raise RuntimeError("bug")


def test_batch_failure_fails_closed() -> None:
    memory = InMemorySpanExporter()
    wrapper = ReconcilingSpanExporter(memory)
    wrapper.pipeline = _Exploding()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(wrapper))
    _strands_turn(provider)
    assert memory.get_finished_spans() == ()  # nothing unprocessed leaves the process
    assert wrapper.batch_failures == 4


def test_delegates_flush_and_shutdown() -> None:
    calls: list[str] = []

    class Recorder(SpanExporter):
        def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
            return SpanExportResult.SUCCESS

        def force_flush(self, timeout_millis: int = 30000) -> bool:
            calls.append("flush")
            return True

        def shutdown(self) -> None:
            calls.append("shutdown")

    wrapper = ReconcilingSpanExporter(Recorder())
    assert wrapper.force_flush()
    wrapper.shutdown()
    assert calls == ["flush", "shutdown"]


@pytest.mark.parametrize("fixture", STRANDS_FIXTURES)
def test_in_process_path_matches_offline_cli(fixture: str) -> None:
    """Fixture spans → SDK ReadableSpans → exporter wrapper gives what `normalize` gives."""
    offline = Pipeline(PipelineConfig()).process_batch(load(fixture))
    expected = {s.span_id: s for s in offline.spans()}

    memory = InMemorySpanExporter()
    wrapper = ReconcilingSpanExporter(memory)
    resources: dict[int, Any] = {}
    scopes: dict[int, Any] = {}
    for s in end_order(list(load(fixture).spans())):  # one export per span, as SimpleSpanProcessor
        wrapper.export([to_readable(s, None, resources, scopes)])
    for out in memory.get_finished_spans():
        got = from_readable(out)
        want = expected[got.span_id]
        assert got.attributes == want.attributes
        assert [(e.name, e.attributes) for e in got.events] == [
            (e.name, e.attributes) for e in want.events
        ]
        assert (got.name, got.kind, got.parent_span_id) == (
            want.name,
            want.kind,
            want.parent_span_id,
        )


def test_sdk_bridge_round_trip() -> None:
    batch = load("strands/1.68.0/default/tool_error.json")
    for s in batch.spans():
        back = from_readable(to_readable(s))
        s.flags = None  # OTLP span flags are recomputed by the SDK encoder on export
        assert otlp_json.encode_span(back) == otlp_json.encode_span(s)


def test_batch_failure_does_not_log_exception_payload(caplog: pytest.LogCaptureFixture) -> None:
    memory = InMemorySpanExporter()
    wrapper = ReconcilingSpanExporter(memory)

    def fail(*args: Any) -> Any:
        raise RuntimeError("private prompt payload")

    wrapper._transform = fail  # type: ignore[method-assign]
    assert wrapper.export([]) is SpanExportResult.FAILURE
    assert "private prompt payload" not in caplog.text
    assert "dropped a batch" in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.parametrize("stage", ["normalize", "enrich"])
def test_pipeline_errors_redact_without_logging_payloads(
    stage: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from agentic_observability_aws.core.model import Span

    pipeline = Pipeline()
    model = Span(
        trace_id="1" * 32,
        span_id="2" * 16,
        name="synthetic",
        attributes={"gen_ai.input.messages": "private prompt payload"},
    )

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("private prompt payload")

    target = pipeline.engine if stage == "normalize" else pipeline
    method = "apply" if stage == "normalize" else "_classify"
    monkeypatch.setattr(target, method, fail)
    pipeline.process_span(model)
    assert "gen_ai.input.messages" not in model.attributes
    assert getattr(pipeline, f"{stage}_failures") == 1
    assert "private prompt payload" not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)
