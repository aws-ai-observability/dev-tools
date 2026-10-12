# Telemetry fixtures

Real spans emitted by upstream libraries, captured with **scripted model responses and botocore
Stubber**. No network calls and no AWS account were involved. All content is synthetic. Local file
paths in stack traces are replaced with `<stdlib>`, `<site-packages>` and `<capture>`.

Format: OTLP/JSON `ExportTraceServiceRequest` with hex trace and span IDs, as the OTLP JSON
encoding specifies.

