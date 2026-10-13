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

## Scenarios

`strands/1.68.0/<mode>/`, where `<mode>` is `default` (no opt-in) or `gen_ai_latest_experimental`
(`OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental`):

| File | What it exercises |
|---|---|
| `single_agent_tool.json` | Agent → model call → tool → model call. `session.id` passed through `trace_attributes` |
| `tool_error.json` | Tool raises. Error status and an `exception` event with a stack trace |
| `tool_loop.json` | Same tool called 5× with identical arguments (loop-detection input) |
| `multi_agent_graph.json` | Two-node `GraphBuilder` graph (`invoke_graph` root) |

`botocore/0.66b2/`:

| File | Operation |
|---|---|
| `converse_success.json` | `Converse` |
| `converse_throttled.json` | `Converse` → `ThrottlingException` (429) |
| `converse_guardrail_intervened.json` | `Converse` with `guardrailConfig`, `stopReason=guardrail_intervened` |
| `apply_guardrail.json` | `ApplyGuardrail` |
| `retrieve.json` | `bedrock-agent-runtime` `Retrieve` |
| `retrieve_and_generate.json` | `bedrock-agent-runtime` `RetrieveAndGenerate` |

## Reproducing

```bash
uv venv .cap && uv pip install --python .cap/bin/python \
  strands-agents==1.68.0 opentelemetry-instrumentation-botocore==0.66b2 \
  opentelemetry-sdk opentelemetry-exporter-otlp-proto-common boto3
cd capture
../.cap/bin/python capture_strands.py single_agent_tool out.json
OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental ../.cap/bin/python capture_strands.py single_agent_tool out.json
../.cap/bin/python capture_botocore.py <out_dir>
```

Timestamps, trace IDs, span IDs and cycle UUIDs change between runs. Everything else is deterministic.
Behaviour that the design depends on is pinned by
`packages/python/tests/test_fixture_contracts.py`.
