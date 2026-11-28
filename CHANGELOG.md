# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning: [SemVer](https://semver.org/).

## [Unreleased]

### Added
- Phase 0 research report with decisions, upstream and competitor comparison, and sources.
- Telemetry fixtures captured from strands-agents 1.68.0 (default and `gen_ai_latest_experimental`)
  and opentelemetry-instrumentation-botocore 0.66b2, plus capture scripts.
- Fixture contract tests pinning the upstream behaviour the design relies on.
- Convention target (semantic-conventions-genai v0.1.0 / core v1.45.0) and the first mapping set
  `otel-genai@0.1.0`.
- ADRs 0001–0007, backlog, revised ROADMAP.md.
- Monorepo scaffold: Python package `agentic_observability_aws` with `--version` CLI, TypeScript package,
  reference Collector config (Collector v0.166.0 components), CI workflow.
