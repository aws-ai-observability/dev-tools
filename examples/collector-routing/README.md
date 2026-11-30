# Multi-backend routing through the Collector

One Collector receives OTLP from your agents, reconciles and redacts it once, and fans out to
every backend you list. Each exporter keeps its own queue and retries, so a slow backend does not
hold up the others.

```text
agents ──OTLP──▶ Collector: memory_limiter → transform/genai → filter/content_events
                            → transform/redact → batch ──▶ CloudWatch, Langfuse, Datadog, Tempo, Jaeger
```

## Local demo (no AWS, no keys)

[`docker-compose.yaml`](docker-compose.yaml) runs the Collector with
[`tempo-jaeger.yaml`](tempo-jaeger.yaml), plus Tempo 2.10 and Jaeger 2.23:

```bash
docker compose -f examples/collector-routing/docker-compose.yaml up -d
agentic-observability-aws telemetry send --retime tests/fixtures/strands/1.68.0/default/multi_agent_graph.json
```

The trace (7 spans) appears in both: Jaeger at <http://localhost:16686>, and Tempo at
`http://localhost:3200/api/traces/<trace id>`. `telemetry send --raw` sends the fixture unchanged,
so the Collector does the reconciling and redacting.

## Choose your backends

```bash
agentic-observability-aws collector config -b cloudwatch -b langfuse -b datadog --write my-collector.yaml
```

| Backend | Exporter | Environment |
|---|---|---|
| `cloudwatch` | `otlphttp` + `sigv4auth` to the X-Ray and CloudWatch Logs OTLP endpoints | `AWS_REGION`, `AGENTIC_OBSERVABILITY_AWS_LOG_GROUP`, AWS credentials |
| `langfuse` | `otlphttp` to `/api/public/otel`, Basic auth | `LANGFUSE_AUTH` (base64 of `pk:sk`), optional `LANGFUSE_OTEL_ENDPOINT` |
| `datadog` | Datadog exporter, Datadog connector for trace metrics | `DD_API_KEY`, optional `DD_SITE` |
| `tempo` | `otlp` (gRPC) | `TEMPO_OTLP_ENDPOINT`, optional `TEMPO_INSECURE` |
| `jaeger` | `otlp` (gRPC) | `JAEGER_OTLP_ENDPOINT`, optional `JAEGER_INSECURE` |

Each generated file lists its environment variables in the header and records the arguments
that made it (`# generated-with:`), so `collector config --check <files>` can tell when it is out
of date. Ready-made configs are in [`collector/config`](../../collector/config). Every one is
validated by the Collector-contrib 0.166.0 binary in the integration tests.

## Content

Generated configs remove prompts, completions, tool arguments and results before any exporter
sees them ([ADR-0004](../../docs/adr/0004-privacy-fail-closed.md)): content attributes are deleted,
content events (`gen_ai.*.message`, `gen_ai.choice`, `gen_ai.client.inference.operation.details`)
dropped, and content keys in other events replaced with `[REDACTED]`. The integration tests check
that this matches the SDK redactor span for span. Pattern detectors (secrets and PII inside other
values) and stack-trace path trimming run in the SDK and CLI.

To send content to a backend built for it, such as Langfuse, generate a dedicated config with
`--keep-content` and run it as a separate Collector, so the content-free routes stay unchanged.
