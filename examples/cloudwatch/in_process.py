"""In-process export to CloudWatch, no Collector (backlog E-06).

Needs AWS: sends a few synthetic spans to the CloudWatch OTLP traces endpoint of AWS_REGION.
Costs: CloudWatch span ingestion for about five spans (Transaction Search pricing). No model calls.

    pip install 'agentic-observability-aws[cloudwatch]'
    AWS_REGION=us-east-1 python examples/cloudwatch/in_process.py

Set CLOUDWATCH_API_KEY to authenticate with an X-Ray API key instead of SigV4.
"""

from __future__ import annotations

import os
import uuid

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

import agentic_observability_aws as aoa
from agentic_observability_aws.integrations.cloudwatch import cloudwatch_span_exporter


def main() -> None:
    provider = TracerProvider(
        resource=Resource.create({"service.name": "aoa-example-in-process"})
    )
    trace.set_tracer_provider(provider)
    exporter = cloudwatch_span_exporter(api_key=os.environ.get("CLOUDWATCH_API_KEY"))
    # Reconcile, enrich and redact every span before it reaches CloudWatch (ADR-0002, ADR-0004).
    result = aoa.configure(exporter=exporter, bedrock_hooks=False)
    print("wrapped:", result.wrapped)

    # The shape Strands emits, with its pre-v0.1.0 names; the toolkit rewrites them on export.
    tracer = provider.get_tracer("strands.telemetry.tracer", "1.68.0")
    session = str(uuid.uuid4())
    with tracer.start_as_current_span("invoke_agent support_agent") as agent:
        agent.set_attribute("gen_ai.operation.name", "invoke_agent")
        agent.set_attribute("gen_ai.agent.name", "support_agent")
        agent.set_attribute("gen_ai.system", "strands-agents")
        agent.set_attribute("session.id", session)
        with tracer.start_as_current_span("chat") as chat:
            chat.set_attribute("gen_ai.operation.name", "chat")
            chat.set_attribute("gen_ai.system", "strands-agents")
            chat.set_attribute("gen_ai.request.model", "us.amazon.nova-lite-v1:0")
            chat.set_attribute("gen_ai.usage.prompt_tokens", 42)
            chat.set_attribute("gen_ai.usage.completion_tokens", 7)
            chat.add_event("gen_ai.user.message", {"content": "Where is order 1234?"})
        with tracer.start_as_current_span("execute_tool lookup_order") as tool:
            tool.set_attribute("gen_ai.operation.name", "execute_tool")
            tool.set_attribute("gen_ai.tool.name", "lookup_order")
            tool.set_attribute("gen_ai.tool.call.arguments", '{"order_id": "1234"}')
    provider.shutdown()  # flushes the batch
    print(f"sent; find session.id={session} in CloudWatch > Application Signals > Transaction Search")


if __name__ == "__main__":
    main()
