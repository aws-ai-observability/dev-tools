# Backlog

Ordered by dependency, then value. IDs are stable. Every item ships with its tests, and anything
touching telemetry shape ships with a fixture contract test.

## v0.1: GenAI telemetry reconciliation, validation and redaction

Status 2026-11-28: all items implemented (✅). Enhancements planned while building are listed below the table.

| ID | Item | Depends on |
|---|---|---|
| V-01 ✅ | OTLP JSON loader → internal span model (IDs, parents, events, resource, scope) | — |
| V-02 ✅ | Mapping-file JSON Schema + loader for `specifications/attribute-mappings/*.yaml` (ADR-0003) | — |
| V-03 ✅ | Rule engine for `rename`, `remove`, `provider_fixup`, `usage_rollup`; idempotence tests on every fixture | V-01, V-02 |
| V-04 ✅ | Cross-span validator: usage double-count, root-span `session.id`, broken parents, duplicate span IDs, malformed timestamps | V-01 |
| V-05 ✅ | `omni` profile: span/batch/resource size, timestamp window, HTTP protocol (ADR-0005) | V-04 |
| V-06 ✅ | Content-exposure findings: content attributes or events present, secrets in stack traces | V-01 |
| V-07 ✅ | Weaver live-check bridge: replay fixtures to a Weaver listener; merge its report (ADR-0007) | V-01 |
| V-08 ✅ | CLI: `telemetry validate` (warn/strict exit codes, `--conformance`), `telemetry normalize`, `telemetry inspect` | V-03–V-07 |
| V-09 ✅ | In-process `SpanProcessor` applying rules; attaches to existing provider (ADR-0002) | V-03 |
| V-10 ✅ | Redactor: attributes, events, stack traces, pattern detectors, fail-closed (ADR-0004) | V-09 |
| V-11 ✅ | Enricher rule: propagate `session.id` to root spans that lack it | V-09 |
| V-12 ✅ | OTTL generator: mapping rules → Collector `transform` statements (OTTL-expressible rules) | V-03 |
| V-13 ✅ | `doctor`: tracer provider owner, exporter endpoint and protocol, credential resolution (read-only) | V-09 |
| V-14 ✅ | Quickstart docs that run entirely on `tests/fixtures` | V-08 |
| V-15 ✅ | SpanProcessor overhead benchmark (p95 added latency per span, documented conditions) | V-09 |

Planned enhancements:

| ID | Item | Benefit |
|---|---|---|
| V-16 ✅ | Content-free fingerprint of tool arguments through redaction | Done in v0.2: `agentic_observability_aws.tool.call.fingerprint` |
| V-17 | Faster detector pass (one combined regex, or skip known-safe attributes) | Lower default-policy cost ([benchmark](../benchmarks/README.md)) |
| V-18 | Fixture of Strands `BedrockModel` + botocore in one trace | A captured trace for `child_provider` derivation |
| V-19 ✅ | Collector-mode content redaction (OTTL for content attributes; event removal) | Done in v0.3 as E-03 |

## v0.2: Bedrock Guardrails, Knowledge Bases and AgentCore

Status 2026-11-29: all items implemented (✅). Notes record where the result differs from the
original wording.

| ID | Item | Notes |
|---|---|---|
| B-01 ✅ | `ApplyGuardrail` enrichment: guardrail ID and version, source, action, policy unit usage | `integrations/bedrock/hooks.py`; `aws.bedrock.guardrail.id` + toolkit attributes |
| B-02 ✅ | `Retrieve` / `RetrieveAndGenerate` enrichment: knowledge-base ID, result count, top score, `gen_ai.retrieval.top_k` | Stays an RPC span, not `gen_ai.retrieval`: semconv-genai v0.1.0 deprecates `gen_ai.retrieval.client` for hosted retrieval |
| B-03 ✅ | `Converse` guardrail metadata (`guardrailConfig` ID and version, intervention flag) on the existing botocore span | Also `InvokeModel` guardrail parameters and RAG `guardrailConfiguration` |
| B-04 ✅ | Versioned Bedrock price table + cost estimate attribute `agentic_observability_aws.cost.estimate_usd` (labelled estimate, includes price-table version) | Generated from the AWS Price List (`specifications/pricing`); 24 models, us-east-1 and us-west-2, plus guardrail policy units |
| B-05 ✅ | Error classification: throttling, timeout, validation, service, guardrail-blocked | Plus `access_denied` and `other`; data in `error-classes@1.yaml` |
| A-01 ✅ | AgentCore correlation checks: `session.id` baggage present, `AgentCore.Runtime.Invoke` parenting | Validator checks + `doctor agentcore`; tested on synthetic traces built from the documented resource attributes |
| A-02 ✅ | Failure taxonomy v1 (infrastructure / model / agent / tool / memory / unknown) with evidence and confidence | `failure-taxonomy@1.yaml`, root-span attributes, `telemetry diagnose`; outcome `failed` / `recovered` |

Planned enhancements:

| ID | Item | Benefit |
|---|---|---|
| V-20 | Captured AgentCore Runtime fixture | A recorded trace alongside the documented-attribute tests |
| V-21 | Prices from AWS Marketplace model offers (Anthropic Claude) | Cost estimates for Marketplace-billed models |
| V-22 | Bedrock hooks for aiobotocore | Guardrail and Knowledge Base attributes for async clients |
| V-23 | Response attributes for `ConverseStream` and `RetrieveAndGenerateStream` | Guardrail action and result counts on streamed calls |

## v0.3: Export and interoperability

Status 2026-11-29: all items implemented (✅).

| ID | Item | Notes |
|---|---|---|
| E-01 ✅ | In-process CloudWatch OTLP exporter: SigV4 (botocore credential chain, per request) or X-Ray API key | `integrations/cloudwatch`; `[cloudwatch]` extra; signs `Content-Type` and `Host` only, as ADOT does |
| E-02 ✅ | `collector config`: generated Collector configs for `cloudwatch`, `langfuse`, `datadog`, `tempo`, `jaeger`, fanned out from one traces pipeline | `# generated-with:` header, `--check` in CI; reference configs in `collector/config`, validated by Collector-contrib 0.166.0 |
| E-03 ✅ | Collector-mode content redaction generated from the default `RedactionPolicy` | `filter/content_events` + `transform/redact`; integration test matches the SDK redactor span for span (was V-19) |
| E-04 ✅ | Builder manifest: Datadog exporter and connector, distribution version 0.3.0 | Upstream components only |
| E-05 ✅ | `telemetry send`: replay OTLP/JSON files to an OTLP/HTTP endpoint, normalized and redacted by default | `--raw`, `--retime`, `-H`; standard library only |
| E-06 ✅ | Reference deployments: `examples/cloudwatch` (in-process and Collector), `examples/collector-routing` (Collector → Tempo + Jaeger) | Integration test: generated Jaeger config → Jaeger 2.23, read back over its API |
| T-01 ✅ | TypeScript span model and OTLP/JSON codec | 64-bit integers beyond `Number.MAX_SAFE_INTEGER` decode to `bigint` |
| T-02 ✅ | Mapping loader validated against the shared JSON Schema (ajv) plus the cross-field checks | Same YAML files, shipped in the npm package |
| T-03 ✅ | Rule engine (`rename`, `remove`, `provider_fixup`, `usage_rollup`), streaming trace state, root `session.id` enrichment | Port of the Python engine |
| T-04 ✅ | Redactor and detectors, tool-argument fingerprints | Fingerprints match the Python SDK byte for byte |
| T-05 ✅ | `ReconcilingSpanExporter`, `reconcilingSpanProcessor()`, `configure()` for OpenTelemetry JS v2 | Wraps the installed provider's exporters; fails closed |
| T-06 ✅ | Golden outputs of the Python pipeline for every fixture (`tests/golden`), reproduced by the TypeScript tests | CI fails when the goldens are stale |
| T-07 ✅ | npm package `agentic-observability-aws` 0.3.0 and `release-typescript.yml` (trusted publishing, provenance) | Tag `ts-v0.3.0` |

Planned enhancements:

| ID | Item | Benefit |
|---|---|---|
| E-07 | `cloudwatch` backend variant with the `bearertokenauth` extension (X-Ray API key) | Collector export from outside AWS without SigV4 credentials |
| E-08 | `telemetry send --aws-sigv4` | Replay fixtures straight into CloudWatch for smoke tests |
| T-08 | Error classes, failure taxonomy and cost estimates in the TypeScript pipeline | The full Python enrichment in Node.js services |
| T-09 | Strands Agents TypeScript SDK fixtures | Mapping evidence captured from the TypeScript framework |

## v0.4: Agentic behavioural observability

Status 2026-12-06: all items implemented (✅). Analysis is explicitly over completed traces;
no streaming buffer or model invocation is installed. See [the guide](behavior.md).

| ID | Item | Notes |
|---|---|---|
| O-01 ✅ | Loop and stagnation heuristics | Repeated sequential tool signatures, periods 1–4; agent scopes cross event-loop wrappers; captured `tool_loop` contract |
| O-02 ✅ | Retry, tool amplification, fan-out, timeout and slow-span rules | Configurable thresholds, failed sequential retry evidence, concurrent work is not a loop |
| O-03 ✅ | Concurrency-aware execution profile | Leaf work vs interval union, uncovered time, peak concurrency, child-clipped self time |
| O-04 ✅ | Trace reconstruction and dependency export | Parent edges, span links, missing parents, cycles, duplicate IDs, invalid time boundaries; iterative traversal |
| O-05 ✅ | CLI and Python public API | `telemetry analyze`, strict exits, redacted annotated output; explicit root anomaly annotation |
| O-06 ✅ | TypeScript completed-trace API | Same report schema and options; captured fixture goldens checked in CI before/after redaction |
| O-07 ✅ | Collector AI-aware tail sampling | Opt-in `--tail-sampling`, redaction first, errors/slow/anomaly/cost/baseline; real Collector decision test |

Planned enhancements:

| ID | Item | Benefit |
|---|---|---|
| O-08 | Bounded streaming trace assembly with eviction/late-span/shutdown contracts | Evaluate complete traces in-process without assuming export batches are traces |
| O-09 | Explicit task-progress and retry-attempt telemetry | Stronger evidence than argument repetition and target/error heuristics |

## v0.5: Chaos engineering observability

Status 2026-12-08: all items implemented (✅). Offline observations over complete request traces;
no fault execution or live AWS calls. See [the guide](chaos.md) and [ADR-0010](adr/0010-offline-chaos-comparison.md).

| ID | Item | Notes |
|---|---|---|
| C-01 ✅ | Versioned experiment metadata and attribute schemas | Generated JSON Schemas; ordered uint64-string windows; bounded labels and enums |
| C-02 ✅ | Explicit correlation and annotation | Root service/window isolation; conflict preservation; exclusion counts |
| C-03 ✅ | Baseline vs fault degradation metrics | Request counts, explicit outcomes, p50/p95, relative latency and absolute failure-rate deltas |
| C-04 ✅ | Sampled recovery evidence | Trailing healthy run, relapse/unknown reset, equal-completion group handling |
| C-05 ✅ | CLI and both SDK APIs | `telemetry compare`, strict exits and redacted annotated export; Python/TypeScript goldens |
| C-06 ✅ | Offline mocks, tool guidance and documentation | Nine synthetic cases, runnable example, FIS/Chaos Toolkit metadata adaptation; no executor |

Deferred enhancements: automatic FIS log / Chaos Toolkit journal adapters; matched workload cohort
keys; statistical uncertainty and causal inference. Streaming assembly remains O-08.

## v0.6: SRE and operational reliability (completed 2026-12-12)

| ID | Item | Evidence |
|---|---|---|
| R-01 ✅ | Explicit task and tool SLIs | Boolean application/evaluator outcomes; unknowns count bad; exact scope |
| R-02 ✅ | Execution latency SLI | Threshold-qualified metric series; request roots only |
| R-03 ✅ | OTel counters in both SDKs | Caller-owned Meter; good/total/unknown; three fixed dimensions |
| R-04 ✅ | Application Signals request generation | Scoped Sum queries, Goal and burn windows; offline botocore contract tests |
| R-05 ✅ | CI reliability gates | Minimum samples, unknown fail closed, target comparison; CLI exits 0/1/2 |
| R-06 ✅ | Contracts, parity and documentation | Nine synthetic goldens, generated config schema, CI example, ADR-0011 |

Deferred: automatic unsampled execution assembly and cross-batch deduplication; metrics backend
export pipelines; multi-SLO config orchestration. These are caller responsibilities in v0.6.
See [ROADMAP.md](../ROADMAP.md) for v1.0.

## v1.0: Production-ready (2026-12-14)

| ID | Item | Evidence |
|---|---|---|
| P-01 ✅ | Stable APIs and migration policy | `tests/api/`, both API guard tests, `api-stability.md` |
| P-02 ✅ | Installed artifacts and compatibility | Wheel-through-sdist isolated install; Node 20/22/24 CI |
| P-03 ✅ | Collector distribution image | Pinned multi-stage build, nonroot/read-only checks, all configs + Jaeger test |
| P-04 ✅ | Release image provenance and scans | GHCR tagged workflow, SBOM/provenance, Trivy gate |
| P-05 ✅ | Privacy hardening | Sanitized diagnostics, all-span-payload fallback, prototype-safe ingestion, Collector error propagation |
| P-06 ✅ | Security maintenance | Locked dependency audits, CodeQL, Dependabot, documented trust boundaries |
| P-07 ✅ | Measured benchmarks | Python/TypeScript scripts and raw 1.0 results with explicit limits |
| P-08 ✅ | Production references and operations | Three architectures, offline ECS request contract, canary and rollback guidance |
| P-09 ✅ | Coordinated release | Version consistency guard; immutable release and registry verification procedure |

Deferred items from earlier milestones remain enhancements. Live AWS canaries belong to each
deployment; microbenchmarks do not prove the application-level 5% latency target. The initial image
is Linux amd64; other architectures require native testing before publication.
