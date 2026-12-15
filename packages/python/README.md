# agentic-observability-aws

AWS-first, OpenTelemetry-native toolkit for agentic AI telemetry built on Amazon Bedrock, Amazon
Bedrock AgentCore and the Strands Agents SDK, viewed in Amazon CloudWatch / CloudWatch Omni or any
OTLP backend.

It reconciles Strands and Bedrock spans to OpenTelemetry semantic-conventions-genai v0.1.0, validates
telemetry across spans, redacts sensitive content before export, and adds agent reliability signals:
error classes, a failure category per failing trace, and Bedrock cost estimates. It exports to
CloudWatch in-process and generates Collector configs that route to CloudWatch, Langfuse, Datadog,
Tempo and Jaeger.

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

Send to CloudWatch without a Collector, or generate a Collector config that routes to several
backends:

```python
from agentic_observability_aws.integrations.cloudwatch import cloudwatch_span_exporter

aoa.configure(exporter=cloudwatch_span_exporter())  # SigV4; api_key=... for an X-Ray API key
```

```bash
agentic-observability-aws collector config -b cloudwatch -b langfuse -b tempo > collector.yaml
agentic-observability-aws telemetry send traces.json --endpoint http://localhost:4318
```

Extras: `[bedrock]` for botocore instrumentation (Bedrock hooks), `[cloudwatch]` for the
CloudWatch OTLP exporter, `[conformance]` for OTel Weaver live-check replay
(`telemetry validate --conformance`). A TypeScript SDK on the same mapping files is on npm:
`agentic-observability-aws`.
Documentation: [quickstart](https://github.com/aws-ai-observability/dev-tools/blob/main/docs/quickstart.md).
License: MIT.

## Behavioral observability (0.4)

Analyze completed traces, reconstruct dependencies and profile overlapping work with the
[behavioral guide](../../docs/behavior.md). Analysis does not mutate input or buffer streaming
export batches. Rules report evidence without names, payloads or exception messages.

## Chaos observability (0.5)

Python `compare_experiment()` / `annotate_experiment()` and `telemetry compare --experiment`
correlate complete request traces with explicit experiment windows, compare baseline/fault latency
and failure rates, and report sampled recovery. Run the [offline example](../../examples/chaos/README.md)
and see the [chaos guide](../../docs/chaos.md) for schemas, thresholds and measurement limits.

See the [v0.6 reliability guide](../../docs/reliability.md) for outcome SLI counters,
Application Signals SLO request generation, OTel metric emission and offline CI gates.

Version 1.x stabilizes the package-root API. Read the
[API and migration contract](https://github.com/aws-ai-observability/dev-tools/blob/main/docs/api-stability.md)
and [production operations guide](https://github.com/aws-ai-observability/dev-tools/blob/main/docs/production.md)
before rollout. Python-only integrations and trust boundaries are documented there.
