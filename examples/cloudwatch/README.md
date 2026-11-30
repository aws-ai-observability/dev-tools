# CloudWatch OTLP: reference deployments

Two ways to send agent telemetry to CloudWatch, where it also appears in CloudWatch Omni and
Application Signals ([ADR-0005](../../docs/adr/0005-omni-via-cloudwatch-otlp.md)). Both reconcile
and redact before export.

**Needs AWS.** Costs: CloudWatch span ingestion (Transaction Search pricing) for the spans you send.
The example sends about five spans and makes no model calls.

## Prerequisites

1. Enable [CloudWatch Transaction Search](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Transaction-Search.html):
   the OTLP traces endpoint requires it.
2. Credentials that may write traces: `xray:PutTraceSegments` for SigV4, or an
   [X-Ray API key](https://docs.aws.amazon.com/xray/latest/devguide/xray-opentelemetry-bearer-token.html)
   (`AWSXRayAPIKeyAccess`) for bearer-token authentication.

## In-process (no Collector)

```bash
pip install 'agentic-observability-aws[cloudwatch]'
AWS_REGION=us-east-1 python examples/cloudwatch/in_process.py
```

[`in_process.py`](in_process.py) uses `cloudwatch_span_exporter()`, an OTLP/HTTP exporter for
`https://xray.<region>.amazonaws.com/v1/traces` that signs each request with SigV4 (botocore
credential chain, read per request) or sends `Authorization: Bearer <key>` when given
`api_key=`. `configure(exporter=...)` wraps it, so spans are reconciled, enriched and redacted on
the export path:

```python
import agentic_observability_aws as aoa
from agentic_observability_aws.integrations.cloudwatch import cloudwatch_span_exporter

aoa.configure(exporter=cloudwatch_span_exporter())            # SigV4, region from AWS_REGION
aoa.configure(exporter=cloudwatch_span_exporter(api_key=key))  # X-Ray API key
```

In AgentCore Runtime, ADOT already exports to CloudWatch: call `aoa.configure()` with no exporter
and it wraps ADOT's exporter instead ([ADR-0002](../../docs/adr/0002-attach-to-existing-tracer-provider.md)).

## Collector

[`collector/config/cloudwatch-otlp.yaml`](../../collector/config/cloudwatch-otlp.yaml) sends traces
to X-Ray and logs to CloudWatch Logs with the `sigv4auth` extension:

```bash
docker run --rm -p 4318:4318 \
  -e AWS_REGION=us-east-1 -e AGENTIC_OBSERVABILITY_AWS_LOG_GROUP=/agents/otlp \
  -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN \
  -v "$PWD/collector/config/cloudwatch-otlp.yaml:/etc/otelcol/config.yaml:ro" \
  otel/opentelemetry-collector-contrib:0.166.0 --config=/etc/otelcol/config.yaml

agentic-observability-aws telemetry send --retime --endpoint http://localhost:4318 \
  tests/fixtures/strands/1.68.0/default/multi_agent_graph.json
```

`--retime` moves the fixture's timestamps to now: CloudWatch accepts spans from the last 14 days
up to 2 hours ahead.
