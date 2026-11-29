# agentic-observability-aws

AWS-first, OpenTelemetry-native toolkit for agentic AI telemetry built on Amazon Bedrock, Amazon
Bedrock AgentCore and the Strands Agents SDK, viewed in Amazon CloudWatch / CloudWatch Omni or any
OTLP backend.

It reconciles Strands and Bedrock spans to OpenTelemetry semantic-conventions-genai v0.1.0, validates
telemetry across spans, redacts sensitive content before export, and adds agent reliability signals:
error classes, a failure category per failing trace, and Bedrock cost estimates.

```bash
pip install agentic-observability-aws
agentic-observability-aws telemetry validate traces.json --profile omni
agentic-observability-aws telemetry normalize traces.json -o normalized.json
agentic-observability-aws telemetry diagnose traces.json   # failure category and cost per trace
```

```python
import agentic_observability_aws as aoa

aoa.configure()  # after ADOT / Strands telemetry setup: reconcile, enrich, classify, redact;
# also adds Guardrail / Knowledge Base attributes to botocore spans
```

Extras: `[bedrock]` for botocore instrumentation (Bedrock hooks), `[conformance]` for OTel Weaver
live-check replay (`telemetry validate --conformance`).
Documentation: [quickstart](https://github.com/aws-ai-observability/dev-tools/blob/main/docs/quickstart.md).
License: MIT.
