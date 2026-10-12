# Telemetry fixtures

Real spans emitted by upstream libraries, captured with **scripted model responses and botocore
Stubber**. No network calls and no AWS account were involved. All content is synthetic. Local file
paths in stack traces are replaced with `<stdlib>`, `<site-packages>` and `<capture>`.

Format: OTLP/JSON `ExportTraceServiceRequest` with hex trace and span IDs, as the OTLP JSON
encoding specifies.

## Captured versions

| Library | Version |
|---|---|
| strands-agents | 1.68.0 |
| opentelemetry-instrumentation-botocore | 0.66b2 |
| opentelemetry-sdk / -api | 1.45.2 |
| opentelemetry-semantic-conventions | 0.66b2 |
| boto3 / botocore | 1.44.13 |

