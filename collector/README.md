# Collector

Reference configs for Collector mode: centralized processing without the SDK in every app.

- `config/cloudwatch-otlp.yaml`: OTLP → CloudWatch OTLP endpoints (traces to X-Ray, logs to CloudWatch
  Logs) with SigV4, as described in the AWS
  [Collector setup guide](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-OTLPSimplesetup.html).
  Telemetry sent here appears in CloudWatch Omni (ADR-0005). Requires `AWS_REGION` and
  `AGENTIC_OBSERVABILITY_AWS_LOG_GROUP`.
- `builder-config.yaml`: ocb manifest with upstream components only, pinned to Collector v0.166.0.
- `Dockerfile`: distroless image around the ocb-built binary.
