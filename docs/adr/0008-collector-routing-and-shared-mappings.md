# ADR-0008: Route to backends through generated Collector configs; share mappings across SDKs

Status: Accepted. Date: 2026-11-29.

## Context
Teams send agent telemetry to CloudWatch and, often, to a second backend: Langfuse for prompt
debugging, Datadog or Grafana Tempo for the rest of their services, Jaeger locally. Each backend
needs its own exporter, endpoint and authentication, and all of them should receive the same
reconciled, content-free spans. Services written in TypeScript need the same reconciliation as
Python services, from the same mapping files.

## Decision
1. **Generated configs.** `collector config --backend …` renders a complete Collector config from
   a backend catalogue (`cloudwatch`, `langfuse`, `datadog`, `tempo`, `jaeger`). The header records
   the arguments (`# generated-with:`), so `collector config --check` regenerates and compares, as
   `collector ottl --check` does for the transform block. Configs use upstream components only, and
   the reference ones are validated by the Collector-contrib binary in the integration tests.
2. **One pipeline, fan-out.** A single traces pipeline runs `memory_limiter → transform/genai →
   filter/content_events → transform/redact → batch` and lists every backend's exporters. Each
   exporter keeps its own queue and retries. Secrets come from environment variables.
3. **Redaction before every exporter.** The content attributes, content events and content event
   keys of the default `RedactionPolicy` (ADR-0004) are generated as Collector processors, so the
   SDK and the Collector remove the same content; an integration test compares them span by span.
   `--keep-content` leaves the processors out for a deliberately separate content route.
4. **In-process CloudWatch export.** `cloudwatch_span_exporter()` signs OTLP/HTTP requests with
   SigV4 (or sends an X-Ray API key as a bearer token) for services that run without a Collector.
5. **TypeScript SDK on the same data.** The TypeScript package reads the same mapping YAML,
   validates it against the same generated JSON Schema, and ports the rule engine, session
   enrichment, tool-argument fingerprints and redactor. Golden files written by the Python
   pipeline (`tests/golden`) are the contract: the TypeScript tests must reproduce every span and
   change, and CI fails when the goldens are stale.

## Consequences
Adding a backend is a catalogue entry plus a regenerated config. A mapping change reaches both
SDKs and the Collector from one file, and the goldens show any behaviour change in review. Error
classes, failure categories and cost estimates run in the Python SDK and CLI, which can process the
output of a TypeScript service offline.
