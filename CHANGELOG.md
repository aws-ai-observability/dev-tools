# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning: [SemVer](https://semver.org/).

## [Unreleased]

## [1.0.0] - 2026-12-14

### Added
- Stable package-root SDK API contract, migration guide and reviewed Python parameter/TypeScript
  export guards. Coordinated Python, TypeScript and Collector versions with a CI consistency check.
- Pinned multi-stage Collector build with a distroless nonroot runtime; actual-image reference-config
  and Jaeger export checks, read-only startup, Trivy gate, tagged GHCR publishing with SBOM/provenance.
- Isolated wheel-through-sdist installation, Node 20/22/24 checks, locked dependency audits,
  CodeQL and scheduled Dependabot updates.
- Reproducible Python/TypeScript export benchmarks and raw results, production operating guide,
  three architecture paths, offline API-validated ECS reference, rollout/rollback and release procedures.

### Security
- Detector failures now clear all span attributes, events, link attributes and status text rather
  than retaining potentially unscanned custom values. Span identity/timing remain available.
- Suppress internal exception payloads from Python pipeline/exporter logs and TypeScript exporter
  failure callbacks. Prototype-shaped OTLP keys are decoded as data without inherited properties.
- Reject nonpositive or unbounded trace-cache capacities; Collector privacy processor errors
  propagate to drop affected data rather than continuing with partially processed content.

### Fixed
- CloudWatch Collector trace exports include the destination log group/stream headers, matching
  the current CloudWatch OTLP setup guidance.

### Compatibility and limits
- Existing supported 0.6 calls remain valid apart from documented security hardening. Mapping,
  chaos and reliability schema versions do not change with the package major version.
- The image initially targets Linux amd64. AWS reference validation is offline; a live-account
  canary and workload-level latency measurement are deployment responsibilities. No full Python/
  TypeScript enrichment parity, complete trace assembly, crash durability or universal PII detection
  is claimed. See `docs/api-stability.md`, `docs/production.md` and `SECURITY.md`.

## [0.6.0] - 2026-12-12

### Added (v0.6: SRE and operational reliability)
- Explicit task/tool success and execution-latency good/total/unknown counters in Python and
  TypeScript. Unknown evidence counts against the SLI; only exact service/agent/environment scope
  becomes metric dimensions. Caller-owned OTel Meter emission before sampling.
- Strict reliability config and bundled generated JSON Schema; Application Signals request-based
  SLO request generation with custom Sum queries, rolling Goal and bounded burn-rate windows.
- Offline minimum-sample CI gates with explicit insufficient-data results. `reliability counters`,
  `reliability gate` and `reliability slo` CLI commands; failure/insufficient exits 1, invalid input 2.
- Nine shared synthetic counter/gate/SLO goldens, botocore request-shape validation, real OTel
  metric-reader tests, CI fixture gate, operating guide, runnable example and ADR-0011.

### Changed
- Python, TypeScript and Collector distribution versions are 0.6.0.

### Limitations
- Complete unsampled executions must be supplied once by the caller. No trace assembly, automatic
  sampling interception, cross-batch deduplication, metrics exporter setup or AWS resource creation.
- Fixture gates evaluate supplied evidence, not production rolling SLOs. Application Signals owns
  production compliance, error budgets and burn rates; missing metrics require separate monitoring.

### Fixed
- npm publishing leaves authentication to OIDC instead of injecting setup-node's dummy token.
  A manual `release_tag` input can retry an existing version-checked tag without retagging;
  the default manual workflow still only builds and tests.

## [0.5.0] - 2026-12-08

### Added (v0.5: Chaos engineering observability)
- Generated experiment metadata and span-attribute JSON Schemas, shipped in both packages.
  Explicit ordered baseline/fault/recovery windows, target service, bounded tool/fault labels,
  precision-preserving uint64 nanosecond strings and semantic validation.
- Python `Experiment`, `Window`, `ResilienceOptions`, `compare_experiment()` and
  `annotate_experiment()`; TypeScript `parseExperiment()`, `compareExperiment()` and
  `annotateExperiment()`. Complete request roots counted once; unrelated, malformed, partial,
  boundary-crossing and conflicting traces excluded with reason counts.
- Per-phase request/outcome counts, known-outcome failure rates and nearest-rank p50/p95 latency;
  configurable p95 latency-percent and failure-rate percentage-point degradation thresholds.
  UNSET remains unknown and insufficient evidence never becomes a healthy comparison.
- Recovery after a trailing consecutive run of explicit successful requests within the baseline
  p95 tolerance; late regressions reset evidence, equal-time completions are evaluated together,
  and recovery time is null until sufficient observations confirm it.
- `telemetry compare --experiment`: text/JSON, threshold options, strict exits and normalized,
  redacted annotated OTLP. Annotation is explicit, idempotent and preserves existing conflicts.
- Nine synthetic chaos-case report goldens shared by both SDKs and checked in CI; offline mock
  example, chaos guide, FIS/Chaos Toolkit metadata adaptation guidance and ADR-0010.

### Changed
- Python, TypeScript and Collector distribution versions are 0.5.0.
- CI smoke-tests the packed npm experiment API and its bundled schema.

### Limitations
- Offline completed request traces only; no fault execution, live AWS calls, journal/log ingestion,
  streaming buffering, statistical significance, causal claims or continuous recovery guarantees.
- Recovery is sampled request evidence. Explicit root OK/ERROR outcomes and complete traces are
  required; workload matching, traffic sampling and clock quality remain operator responsibilities.

## [0.4.0] - 2026-12-06

### Added (v0.4: Agentic behavioural observability)
- Python `analyze_behavior()` and TypeScript `analyzeBehavior()`: deterministic completed-trace
  rules for sequential tool loops (periods 1–4), unchanged-argument stagnation, retry-like
  amplification, tool-call amplification, concurrent fan-out, timeouts and slow spans.
  Configurable thresholds; agent scoping crosses Strands event-loop cycles and separates nested agents.
- `profile_trace()` / `profileTrace()`: wall time, summed leaf work, active interval union,
  uncovered time, peak concurrency and per-span self time with clipped child intervals.
- `reconstruct_trace()` / `reconstructTrace()`: parent edges, span links, roots, missing parents,
  cycles, duplicate IDs and children outside parent intervals. Ambiguous structure/timestamps
  suppress behavioral rules, with no recursion limit on reconstruction.
- `telemetry analyze`: text or JSON reports, `--strict`, threshold options and
  `--annotated-output` for normalized/redacted OTLP with root anomaly flags.
- Explicit `annotate_behavior()` / `annotateBehavior()` for completed-trace sampling metadata.
- `collector config --tail-sampling`: opt-in errors, latency, boolean anomaly, fractional per-span
  estimated cost and 10% baseline policies, after redaction and before batching. Generated Tempo
  reference, real Collector config/decision tests and a decimal OTTL cost comparison.
- Content-free analysis goldens for all 14 captured fixtures, reproduced by both SDKs before and
  after redaction; CI enforces freshness and smoke-tests the packed npm analysis API.
- Behavioral guide, runnable offline example, backlog O-01–O-07 and ADR-0009.

### Changed
- Python, TypeScript and Collector distribution versions are 0.4.0.
- npm packages include the shared reliability-model specifications used for timeout classification.

### Limitations
- Findings are observed-pattern heuristics, not task correctness or actual CPU utilization.
  Completed-trace APIs do not buffer streaming spans; normal `configure()` behavior is unchanged.
- Collector anomaly sampling requires explicit root annotations. Decision wait, capacity and
  routing every trace to one sampler require workload-specific configuration.

## [0.3.0] - 2026-11-30

### Added (v0.3: Export and interoperability)
- `cloudwatch_span_exporter()`: OTLP/HTTP span exporter for the CloudWatch traces endpoint, with SigV4
  (botocore credential chain, read per request) or an X-Ray API key as a bearer token; new
  `[cloudwatch]` extra (E-01).
- `collector config --backend cloudwatch|langfuse|datadog|tempo|jaeger`: complete Collector configs
  that fan out to several backends from one traces pipeline, with `--write`, `--check` and
  `--keep-content`. Reference configs in `collector/config` for each backend and a multi-backend one;
  CI checks they are current (E-02).
- Collector-mode content redaction generated from the default redaction policy:
  `filter/content_events` and `transform/redact` run before every exporter (E-03, was V-19).
- Datadog exporter and connector in the Collector builder manifest (E-04).
- `telemetry send`: replay OTLP/JSON files to an OTLP/HTTP endpoint, normalized and redacted by
  default (`--raw`, `--retime`, `--header`) (E-05).
- Reference deployments: `examples/cloudwatch` and `examples/collector-routing` (E-06).
- TypeScript SDK `agentic-observability-aws` on npm: OTLP/JSON codec, mapping loader validated by
  the shared JSON Schema, rule engine, root `session.id` enrichment, tool-argument fingerprints,
  redactor, `ReconcilingSpanExporter`, `reconcilingSpanProcessor()` and `configure()` for
  OpenTelemetry JS v2 (T-01 to T-05, T-07).
- Golden outputs of the Python pipeline for every fixture (`tests/golden`), reproduced by the
  TypeScript tests (T-06).
- ADR-0008: routing through generated Collector configs, and mappings shared across SDKs.

### Changed
- `collector/config/cloudwatch-otlp.yaml` is generated by `collector config` and now redacts content;
  its components are named `sigv4auth/xray`, `otlphttp/cloudwatch_traces` and
  `otlphttp/cloudwatch_logs`.
- The `[dev]` extra includes `opentelemetry-exporter-otlp-proto-http` for the exporter tests.

## [0.2.0] - 2026-11-29

### Added (v0.2: Bedrock Guardrails, Knowledge Bases and AgentCore)
- Bedrock hooks chained onto botocore instrumentation (`configure()`, `instrument_bedrock()`):
  guardrail ID, version, source, action and policy units on `ApplyGuardrail` (B-01); knowledge-base
  ID, `gen_ai.retrieval.top_k`, result count, top score and citation count on `Retrieve` and
  `RetrieveAndGenerate` (B-02); guardrail ID, version and intervention on `Converse` and
  `InvokeModel` (B-03). No request or response content is recorded.
- Versioned Bedrock price table generated from the public AWS Price List
  (`specifications/pricing/aws-bedrock@20261129014822.yaml`) and the
  `agentic_observability_aws.cost.estimate_usd` / `.cost.price_table` attributes on Bedrock model
  and guardrail spans (B-04).
- Error classes (`error-classes@1`): throttling, timeout, access_denied, validation, service,
  guardrail_blocked, other, as `agentic_observability_aws.error.class` (B-05).
- AgentCore correlation checks in `telemetry validate` and `doctor agentcore` (A-01).
- Failure taxonomy v1 (`failure-taxonomy@1`) with root-cause span, evidence, confidence and outcome;
  root-span attributes and `telemetry diagnose` (A-02).
- `Report.diagnoses` and `Report.trace_costs`; `Report` and `instrument_bedrock` exported from the
  package root.

### Changed
- Tool-call arguments are fingerprinted before redaction (`agentic_observability_aws.tool.call.fingerprint`),
  so `TOOL-REPEATED-IDENTICAL-CALL` works on normalized telemetry (V-16).
- `telemetry normalize` adds error classes, failure categories and cost estimates by default
  (`--no-classify`, `--no-cost`, `--region`).
- Wheels and sdists also ship `specifications/pricing` and `specifications/reliability-models`.
- `[dev]` extra includes boto3 and opentelemetry-instrumentation-botocore for the Stubber-based
  hook tests.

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
