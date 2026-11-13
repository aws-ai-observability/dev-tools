# ADR-0003: Declarative, versioned convention mappings

Status: Accepted. Date: 2026-11-27.

## Context
GenAI conventions moved to `open-telemetry/semantic-conventions-genai`. v0.1.0 (2026-11-21, on core
v1.45.0) is its first release and contains breaking renames. Strands 1.68.0 and botocore 0.66b2
both emit pre-v0.1.0 names (see
[specifications/semantic-conventions](../../specifications/semantic-conventions/README.md)).

## Decision
- **Target: semantic-conventions-genai v0.1.0 / core v1.45.0**, recorded in
  `specifications/semantic-conventions/target.yaml`. Moving to a new release is a new mapping file,
  never an in-place edit.
- Mappings live as data in `specifications/attribute-mappings/<profile>@<version>.yaml`, with each
  rule keyed by `source@version`. One mapping set drives:
  1. the Python `SpanProcessor`,
  2. the offline CLI (`telemetry normalize|validate`),
  3. generated OTel Collector `transform` processor OTTL statements.
- Every rule cites a fixture and a contract test. Rules are idempotent.

## Consequences
- The same behaviour holds in SDK and Collector mode, and the TypeScript SDK reuses the files.
- Rules OTTL cannot express (`usage_rollup`, `provider_fixup`, which need parent/child context) are
  marked SDK and CLI only.
