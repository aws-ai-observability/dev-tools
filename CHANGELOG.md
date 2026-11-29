# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning: [SemVer](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-11-28

### Added (v0.1: GenAI telemetry reconciliation, validation and redaction)
- OTLP/JSON loader and writer, and the internal span model (V-01). JSON Lines input is merged.
- Mapping-file models, loader and generated JSON Schema
  (`specifications/telemetry-schemas/attribute-mapping.schema.json`) (V-02). The `otel-genai@0.1.0`
  mapping now declares its sources and provider-derivation rules as data.
- Rule engine for `rename`, `remove`, `provider_fixup` and `usage_rollup`. It is stateful per
  trace, so the same code runs offline and in-process. Idempotent on every fixture (V-03).
- Validator: cross-span checks (V-04), the `omni` profile for CloudWatch OTLP limits and
  root-span `session.id` (V-05), content-exposure checks that never echo matched values (V-06),
  and an OTel Weaver live-check bridge over gRPC, verified against Weaver v0.28.0 (V-07).
- CLI: `telemetry validate | normalize | inspect`, `collector ottl`, `doctor`, `doctor omni` (V-08, V-12, V-13).
- `configure()` and `ReconcilingSpanExporter`: wrap the exporters of the existing TracerProvider (V-09).
- Redactor for attributes, events and stack traces, with pattern detectors and fail-closed handling (V-10).
- Root `session.id` enrichment (V-11).
- OTTL generator; the reference Collector config's `transform/genai` block is now generated and
  checked in CI. Verified against Collector-contrib 0.166.0 (V-12).
- Quickstart that runs on fixtures and is executed by the test suite (V-14).
- Export-path overhead benchmark with documented conditions (V-15).
- `[conformance]` extra (`opentelemetry-exporter-otlp-proto-grpc`).
- Integration tests (`AOA_INTEGRATION=1`) against real Weaver and Collector containers.

### Changed
- Package version 0.1.0. Wheels and sdists include `specifications/` (Hatch build hook).

### Added (v0.0)
- Phase 0 research report with decisions, upstream and competitor comparison, and sources.
- Telemetry fixtures captured from strands-agents 1.68.0 (default and `gen_ai_latest_experimental`)
  and opentelemetry-instrumentation-botocore 0.66b2, plus capture scripts.
- Fixture contract tests pinning the upstream behaviour the design relies on.
- Convention target (semantic-conventions-genai v0.1.0 / core v1.45.0) and the first mapping set
  `otel-genai@0.1.0`.
- ADRs 0001–0007, backlog, revised ROADMAP.md.
- Monorepo scaffold: Python package `agentic_observability_aws` with `--version` CLI, TypeScript package,
  reference Collector config (Collector v0.166.0 components), CI workflow.
