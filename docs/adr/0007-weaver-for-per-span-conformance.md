# ADR-0007: Per-span conformance via OTel Weaver; the toolkit owns cross-span rules

Status: Accepted. Date: 2026-11-27.

## Context
OTel Weaver (v0.28.0) `registry live-check` receives OTLP and checks each signal against a resolved
semconv registry with advisors such as `missing_attribute` and `type_mismatch`. The OpenTelemetry
project uses it for GenAI instrumentation conformance.

## Decision
- `agentic-observability-aws telemetry validate --conformance` replays fixture OTLP JSON into a Weaver live-check
  listener configured with semantic-conventions-genai v0.1.0, and merges Weaver's report into the
  toolkit's findings. Weaver is an optional external binary or Docker image, not a Python dependency.
- The toolkit's own validator implements only rules Weaver's per-signal advisors cannot express:
  - cross-span: usage double-count, root-span `session.id`, parent integrity, duplicate span IDs,
    repeated identical tool calls;
  - source-specific: framework name used as provider;
  - AWS endpoint limits (ADR-0005);
  - content exposure (ADR-0004).

## Consequences
No duplicate schema engine. Each finding carries a `source` field (`weaver` or `agentic-observability-aws`).
