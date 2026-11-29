"""B-01 to B-03: Bedrock hooks on real botocore instrumentation, with botocore Stubber (no network).

The requests and responses mirror tests/fixtures/capture/capture_botocore.py.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber
from opentelemetry.instrumentation.botocore import BotocoreInstrumentor
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agentic_observability_aws.core import attributes as A
from agentic_observability_aws.core import sdk_bridge
from agentic_observability_aws.exporters.reconciling import ReconcilingSpanExporter
from agentic_observability_aws.integrations.bedrock import hooks
from agentic_observability_aws.processors.pipeline import PipelineConfig

NOVA = "amazon.nova-pro-v1:0"
QUERY = "Synthetic query about secret-project-x"
PASSAGE = "Synthetic passage mentioning secret-project-x"
UNITS = (
    "topicPolicyUnits",
    "contentPolicyUnits",
    "wordPolicyUnits",
    "sensitiveInformationPolicyUnits",
    "sensitiveInformationPolicyFreeUnits",
    "contextualGroundingPolicyUnits",
)


def guardrail_response(action: str = "NONE", **units: int) -> dict[str, Any]:
    return {
        "usage": {k: units.get(k, 0) for k in UNITS},
        "action": action,
        "outputs": [],
        "assessments": [],
    }


@pytest.fixture
def aws_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIDEXAMPLEFIXTURE00")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "fixture-secret-not-real")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.delenv("AWS_PROFILE", raising=False)


@pytest.fixture
def spans(aws_env: None) -> Iterator[InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    inst = BotocoreInstrumentor()
    inst.instrument(tracer_provider=provider)
    try:
        assert hooks.instrument().status == "installed"
        yield exporter
    finally:
        inst.uninstrument()
        inst.request_hook = inst.response_hook = None


def only(exporter: InMemorySpanExporter) -> ReadableSpan:
    (span,) = exporter.get_finished_spans()
    return span


def attrs(span: ReadableSpan) -> dict[str, Any]:
    return dict(span.attributes or {})


def test_apply_guardrail(spans: InMemorySpanExporter) -> None:
    rt = boto3.client("bedrock-runtime")
    with Stubber(rt) as st:
        st.add_response(
            "apply_guardrail",
            {
                "usage": {
                    "topicPolicyUnits": 1,
                    "contentPolicyUnits": 2,
                    "wordPolicyUnits": 1,
                    "sensitiveInformationPolicyUnits": 1,
                    "sensitiveInformationPolicyFreeUnits": 0,
                    "contextualGroundingPolicyUnits": 0,
                },
                "action": "GUARDRAIL_INTERVENED",
                "outputs": [{"text": "Blocked (synthetic)."}],
                "assessments": [],
            },
        )
        rt.apply_guardrail(
            guardrailIdentifier="gr-fixture",
            guardrailVersion="1",
            source="INPUT",
            content=[{"text": {"text": QUERY}}],
        )
    a = attrs(only(spans))
    assert a[A.GUARDRAIL_ID] == "gr-fixture"
    assert a[A.GUARDRAIL_VERSION] == "1"
    assert a[A.GUARDRAIL_SOURCE] == "INPUT"
    assert a[A.GUARDRAIL_ACTION] == "GUARDRAIL_INTERVENED"
    assert a[A.GUARDRAIL_INTERVENED] is True
    assert a[A.GUARDRAIL_USAGE_PREFIX + "content_policy_units"] == 2
    assert a[A.PROVIDER] == "aws.bedrock"
    assert QUERY not in repr(a) and "Blocked" not in repr(a)


def test_converse_guardrail_metadata(spans: InMemorySpanExporter) -> None:
    rt = boto3.client("bedrock-runtime")
    with Stubber(rt) as st:
        st.add_response(
            "converse",
            {
                "output": {"message": {"role": "assistant", "content": [{"text": "Blocked."}]}},
                "stopReason": "guardrail_intervened",
                "usage": {"inputTokens": 30, "outputTokens": 4, "totalTokens": 34},
                "metrics": {"latencyMs": 200},
            },
        )
        rt.converse(
            modelId=NOVA,
            messages=[{"role": "user", "content": [{"text": QUERY}]}],
            guardrailConfig={"guardrailIdentifier": "gr-fixture", "guardrailVersion": "2"},
        )
    a = attrs(only(spans))
    assert (a[A.GUARDRAIL_ID], a[A.GUARDRAIL_VERSION]) == ("gr-fixture", "2")
    assert a[A.GUARDRAIL_INTERVENED] is True
    assert a["gen_ai.system"] == "aws.bedrock"  # botocore's own attributes are untouched


def test_retrieve(spans: InMemorySpanExporter) -> None:
    art = boto3.client("bedrock-agent-runtime")
    with Stubber(art) as st:
        st.add_response(
            "retrieve",
            {
                "retrievalResults": [
                    {"content": {"text": PASSAGE}, "score": 0.91},
                    {"content": {"text": PASSAGE}, "score": 0.42},
                ]
            },
        )
        art.retrieve(
            knowledgeBaseId="KBFIXTURE01",
            retrievalQuery={"text": QUERY},
            retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": 5}},
        )
    span = only(spans)
    a = attrs(span)
    assert a[A.KNOWLEDGE_BASE_ID] == a[A.DATA_SOURCE_ID] == "KBFIXTURE01"
    assert a[A.RETRIEVAL_TOP_K] == 5
    assert a[A.RETRIEVAL_RESULT_COUNT] == 2
    assert a[A.RETRIEVAL_TOP_SCORE] == pytest.approx(0.91)
    assert A.OPERATION not in a  # gen_ai.retrieval.client is deprecated in v0.1.0; stays RPC
    assert a["rpc.method"] == "Retrieve"
    blob = repr(a)
    assert QUERY not in blob and PASSAGE not in blob


def test_retrieve_and_generate(spans: InMemorySpanExporter) -> None:
    art = boto3.client("bedrock-agent-runtime")
    with Stubber(art) as st:
        st.add_response(
            "retrieve_and_generate",
            {
                "sessionId": "fixture-rag-session",
                "output": {"text": "Synthetic RAG answer."},
                "citations": [
                    {"retrievedReferences": [{"content": {"text": PASSAGE}}] * 3},
                    {"retrievedReferences": [{"content": {"text": PASSAGE}}]},
                ],
                "guardrailAction": "NONE",
            },
        )
        art.retrieve_and_generate(
            input={"text": QUERY},
            retrieveAndGenerateConfiguration={
                "type": "KNOWLEDGE_BASE",
                "knowledgeBaseConfiguration": {
                    "knowledgeBaseId": "KBFIXTURE01",
                    "modelArn": f"arn:aws:bedrock:us-east-1::foundation-model/{NOVA}",
                    "generationConfiguration": {
                        "guardrailConfiguration": {"guardrailId": "gr-rag", "guardrailVersion": "3"}
                    },
                },
            },
        )
    a = attrs(only(spans))
    assert a[A.KNOWLEDGE_BASE_ID] == "KBFIXTURE01"
    assert a[A.REQUEST_MODEL] == NOVA
    assert (a[A.GUARDRAIL_ID], a[A.GUARDRAIL_VERSION]) == ("gr-rag", "3")
    assert a[A.GUARDRAIL_INTERVENED] is False
    assert a[A.RETRIEVAL_CITATION_COUNT] == 2
    assert a[A.RETRIEVAL_RESULT_COUNT] == 4
    assert a[A.CONVERSATION_ID] == "fixture-rag-session"
    assert "Synthetic RAG answer" not in repr(a)


def test_error_response_adds_no_response_attributes(spans: InMemorySpanExporter) -> None:
    art = boto3.client("bedrock-agent-runtime")
    with Stubber(art) as st:
        st.add_client_error(
            "retrieve", service_error_code="ThrottlingException", http_status_code=429
        )
        with pytest.raises(art.exceptions.ThrottlingException):
            art.retrieve(knowledgeBaseId="KBFIXTURE01", retrievalQuery={"text": QUERY})
    a = attrs(only(spans))
    assert a[A.KNOWLEDGE_BASE_ID] == "KBFIXTURE01"
    assert A.RETRIEVAL_RESULT_COUNT not in a


def test_existing_hooks_are_kept_and_install_is_idempotent(aws_env: None) -> None:
    calls: list[str] = []
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    inst = BotocoreInstrumentor()
    inst.instrument(
        tracer_provider=provider,
        request_hook=lambda *_: calls.append("request"),
        response_hook=lambda *_: calls.append("response"),
    )
    try:
        assert hooks.instrument().status == "installed"
        assert hooks.instrument().status == "already_installed"
        assert hooks.installed()
        rt = boto3.client("bedrock-runtime")
        with Stubber(rt) as st:
            st.add_response("apply_guardrail", guardrail_response())
            rt.apply_guardrail(
                guardrailIdentifier="gr", guardrailVersion="1", source="OUTPUT", content=[]
            )
        assert calls == ["request", "response"]
        assert attrs(only(exporter))[A.GUARDRAIL_ACTION] == "NONE"
    finally:
        inst.uninstrument()
        inst.request_hook = inst.response_hook = None


def test_not_instrumented_is_left_alone() -> None:
    assert not BotocoreInstrumentor().is_instrumented_by_opentelemetry
    assert hooks.instrument().status == "botocore_not_instrumented"
    assert not hooks.installed()


def test_failing_hook_never_breaks_the_call(
    spans: InMemorySpanExporter, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_: Any) -> dict[str, Any]:
        raise RuntimeError("hook bug")

    monkeypatch.setattr(hooks, "request_attributes", boom)
    rt = boto3.client("bedrock-runtime")
    with Stubber(rt) as st:
        st.add_response("apply_guardrail", guardrail_response())
        rt.apply_guardrail(
            guardrailIdentifier="gr", guardrailVersion="1", source="INPUT", content=[]
        )
    assert A.GUARDRAIL_ACTION in attrs(only(spans))


def test_pipeline_prices_guardrail_and_nova_spans(spans: InMemorySpanExporter) -> None:
    """End to end: hooks → exporter wrapper → cost estimate on the exported span."""
    out = InMemorySpanExporter()
    wrapper = ReconcilingSpanExporter(out, PipelineConfig())
    rt = boto3.client("bedrock-runtime")
    with Stubber(rt) as st:
        st.add_response(
            "apply_guardrail", guardrail_response(contentPolicyUnits=10, topicPolicyUnits=10)
        )
        st.add_response(
            "converse",
            {
                "output": {"message": {"role": "assistant", "content": [{"text": "ok"}]}},
                "stopReason": "end_turn",
                "usage": {"inputTokens": 1000, "outputTokens": 500, "totalTokens": 1500},
                "metrics": {"latencyMs": 100},
            },
        )
        rt.apply_guardrail(
            guardrailIdentifier="gr", guardrailVersion="1", source="INPUT", content=[]
        )
        rt.converse(modelId=f"us.{NOVA}", messages=[{"role": "user", "content": [{"text": "q"}]}])
    wrapper.export(spans.get_finished_spans())
    guard, chat = (sdk_bridge.from_readable(s) for s in out.get_finished_spans())
    # 10 content + 10 topic units at $0.15 per 1,000 units each (us-east-1).
    assert guard.attributes[A.COST_ESTIMATE_USD] == pytest.approx(0.003)
    # 1,000 in at $0.80/M + 500 out at $3.20/M (us. profile bills at the Region's price).
    assert chat.attributes[A.COST_ESTIMATE_USD] == pytest.approx(0.0024)
    assert chat.attributes[A.COST_PRICE_TABLE] == "aws-bedrock@20261129014822"
    assert chat.attributes[A.PROVIDER] == "aws.bedrock"
