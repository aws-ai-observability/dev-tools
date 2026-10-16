"""Capture opentelemetry-instrumentation-botocore spans for Bedrock with botocore Stubber.

No network: Stubber short-circuits every call. Credentials are fake, non-functional values.
Usage: python capture_botocore.py <out_dir>
"""

from __future__ import annotations

import os
import sys

os.environ.update({
    "AWS_ACCESS_KEY_ID": "AKIDEXAMPLEFIXTURE00",
    "AWS_SECRET_ACCESS_KEY": "fixture-secret-not-real",
    "AWS_DEFAULT_REGION": "us-east-1",
})

import boto3  # noqa: E402
from botocore.stub import Stubber  # noqa: E402
from opentelemetry import trace  # noqa: E402
from opentelemetry.instrumentation.botocore import BotocoreInstrumentor  # noqa: E402
from opentelemetry.sdk.resources import Resource  # noqa: E402
from opentelemetry.sdk.trace import TracerProvider  # noqa: E402
from opentelemetry.sdk.trace.export import SimpleSpanProcessor  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter  # noqa: E402
from otlp_json import to_otlp_json  # noqa: E402

exporter = InMemorySpanExporter()
provider = TracerProvider(resource=Resource.create({"service.name": "fixture-bedrock-client"}))
provider.add_span_processor(SimpleSpanProcessor(exporter))
trace.set_tracer_provider(provider)
BotocoreInstrumentor().instrument(tracer_provider=provider)

MODEL = "anthropic.claude-fixture-v1"
out_dir = sys.argv[1]


def dump(name: str) -> None:
    spans = exporter.get_finished_spans()
    with open(os.path.join(out_dir, f"{name}.json"), "w") as fh:
        fh.write(to_otlp_json(spans))
    print(f"{name}: {len(spans)} spans")
    exporter.clear()


rt = boto3.client("bedrock-runtime")

# 1. Converse success
with Stubber(rt) as st:
    st.add_response("converse", {
        "output": {"message": {"role": "assistant", "content": [{"text": "Synthetic answer."}]}},
        "stopReason": "end_turn",
        "usage": {"inputTokens": 42, "outputTokens": 7, "totalTokens": 49},
        "metrics": {"latencyMs": 310},
    }, {"modelId": MODEL, "messages": [{"role": "user", "content": [{"text": "Synthetic question?"}]}],
        "inferenceConfig": {"maxTokens": 256, "temperature": 0.2}})
    rt.converse(modelId=MODEL, messages=[{"role": "user", "content": [{"text": "Synthetic question?"}]}],
                inferenceConfig={"maxTokens": 256, "temperature": 0.2})
dump("converse_success")

# 2. Converse throttled
with Stubber(rt) as st:
    st.add_client_error("converse", service_error_code="ThrottlingException",
                        service_message="Too many requests (synthetic)", http_status_code=429)
    try:
        rt.converse(modelId=MODEL, messages=[{"role": "user", "content": [{"text": "Synthetic?"}]}])
    except rt.exceptions.ThrottlingException:
        pass
dump("converse_throttled")

# 3. Converse with guardrail intervention
with Stubber(rt) as st:
    st.add_response("converse", {
        "output": {"message": {"role": "assistant", "content": [{"text": "Blocked (synthetic)."}]}},
        "stopReason": "guardrail_intervened",
        "usage": {"inputTokens": 30, "outputTokens": 4, "totalTokens": 34},
        "metrics": {"latencyMs": 200},
    })
    rt.converse(modelId=MODEL, messages=[{"role": "user", "content": [{"text": "Synthetic?"}]}],
                guardrailConfig={"guardrailIdentifier": "gr-fixture", "guardrailVersion": "1"})
dump("converse_guardrail_intervened")

# 4. ApplyGuardrail (bedrock-runtime, not in the extension's handled operations)
with Stubber(rt) as st:
    st.add_response("apply_guardrail", {
        "usage": {"topicPolicyUnits": 1, "contentPolicyUnits": 1, "wordPolicyUnits": 1,
                  "sensitiveInformationPolicyUnits": 1, "sensitiveInformationPolicyFreeUnits": 0,
                  "contextualGroundingPolicyUnits": 0},
        "action": "GUARDRAIL_INTERVENED",
        "outputs": [{"text": "Blocked (synthetic)."}],
        "assessments": [],
    })
    rt.apply_guardrail(guardrailIdentifier="gr-fixture", guardrailVersion="1", source="INPUT",
                       content=[{"text": {"text": "Synthetic input"}}])
dump("apply_guardrail")

# 5. bedrock-agent-runtime Retrieve and RetrieveAndGenerate (no extension registered)
art = boto3.client("bedrock-agent-runtime")
with Stubber(art) as st:
    st.add_response("retrieve", {"retrievalResults": [
        {"content": {"text": "Synthetic passage."}, "score": 0.91,
         "location": {"type": "S3", "s3Location": {"uri": "s3://fixture-bucket/doc.txt"}}}]})
    art.retrieve(knowledgeBaseId="KBFIXTURE01", retrievalQuery={"text": "Synthetic query"})
dump("retrieve")

with Stubber(art) as st:
    st.add_response("retrieve_and_generate", {
        "sessionId": "fixture-rag-session", "output": {"text": "Synthetic RAG answer."}, "citations": []})
    art.retrieve_and_generate(input={"text": "Synthetic query"}, retrieveAndGenerateConfiguration={
        "type": "KNOWLEDGE_BASE",
        "knowledgeBaseConfiguration": {"knowledgeBaseId": "KBFIXTURE01",
                                       "modelArn": f"arn:aws:bedrock:us-east-1::foundation-model/{MODEL}"}})
dump("retrieve_and_generate")
