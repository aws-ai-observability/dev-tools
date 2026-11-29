# Collector

Reference configs for Collector mode: centralized processing without the SDK in every app.

- `config/cloudwatch-otlp.yaml`: OTLP → CloudWatch OTLP endpoints (traces to X-Ray, logs to CloudWatch
  Logs) with SigV4, as described in the AWS
  [Collector setup guide](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-OTLPSimplesetup.html).
  Telemetry sent here appears in CloudWatch Omni (ADR-0005). Requires `AWS_REGION` and
  `AGENTIC_OBSERVABILITY_AWS_LOG_GROUP`. Its `transform/genai` block is generated from
  `specifications/attribute-mappings/otel-genai@0.1.0.yaml`: regenerate it with
  `agentic-observability-aws collector ottl --write collector/config/cloudwatch-otlp.yaml`
  (CI fails when it is stale). Usage rollup, child-span provider derivation, root `session.id`
  enrichment, event/stack-trace redaction, error classes, failure categories, tool-argument
  fingerprints and cost estimates work across spans and data files, and run in the SDK and CLI.
  The Bedrock Guardrail / Knowledge Base attributes are added at instrumentation time, in the
  application.
- `builder-config.yaml`: ocb manifest with upstream components only, pinned to Collector v0.166.0.
- `Dockerfile`: distroless image around the ocb-built binary.
