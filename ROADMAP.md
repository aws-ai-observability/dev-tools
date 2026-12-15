# Roadmap

This is the working plan after Phase 0 (completed 2026-11-27). It records every departure from the
original project specification (section numbers below refer to it) and the evidence for it.

## Changes from the original specification

| Original plan | Decision | Evidence ([Phase 0 report](docs/research/phase-0-report.md)) |
|---|---|---|
| v0.1 flagship: Strands normalization to GenAI + OpenInference | v0.1: **reconcile Strands and botocore output to semconv-genai v0.1.0**, cross-span validation, fail-closed redaction. OpenInference via the upstream processor | Strands emits GenAI natively but with pre-v0.1.0 names. `openinference-instrumentation-strands-agents` already exists |
| "Verify current conventions" | Target **semantic-conventions-genai v0.1.0 / core v1.45.0** | First standalone GenAI release (2026-11-21) |
| §5.3 validator checks schema conformance | **Per-span conformance through OTel Weaver live-check**. Toolkit owns cross-span, source-specific and AWS rules | Weaver already ships `missing_attribute` / `type_mismatch` advisors ([ADR-0007](docs/adr/0007-weaver-for-per-span-conformance.md)) |
| §4.4 "Omni integration" adapter | Omni validation profile + CloudWatch OTLP export configs + `doctor omni` + root `session.id` enrichment | Omni reads existing CloudWatch data. Strands graph roots lack `session.id` ([ADR-0005](docs/adr/0005-omni-via-cloudwatch-otlp.md)) |
| §5.4 redaction | Covers events and stack traces too, with in-value patterns | Strands records content with no opt-in, in events and attributes ([ADR-0004](docs/adr/0004-privacy-fail-closed.md)) |
| §4.2 Bedrock instrumentation | Reuse botocore for Converse and InvokeModel. Build ApplyGuardrail, Retrieve, RetrieveAndGenerate and Converse guardrail metadata | botocore 0.66b2 has no GenAI telemetry for those operations |
| B-02: Knowledge Base calls as `gen_ai.retrieval` spans | Keep the botocore RPC span; add `aws.bedrock.knowledge_base.id`, `gen_ai.data_source.id`, `gen_ai.retrieval.top_k` and toolkit counts | semantic-conventions-genai v0.1.0 deprecates `gen_ai.retrieval.client`: hosted retrieval calls follow RPC/database conventions |
| §7 cost tracking from a hand-kept price list | Price tables generated from the public AWS Price List, versioned by offer version | A generated table can be refreshed and audited, and every estimate names the table it used |
| §5.4 redaction in Collector mode | Generated from the same `RedactionPolicy` as `filter` + `transform` processors; pattern detectors run in the SDK and CLI | Name-based removal is exact in OTTL; the integration test matches the SDK redactor span for span ([ADR-0008](docs/adr/0008-collector-routing-and-shared-mappings.md)) |
| §6.3 multi-agent topology | Machine-readable dependency export only | Omni discovers topology and RED metrics |
| §7.2 SLO engine computes compliance | Toolkit emits good/total counters and generates **Application Signals request-based SLO** definitions | Application Signals supports SLOs on any CloudWatch metric, with burn rates and error budgets ([ADR-0006](docs/adr/0006-slos-via-application-signals.md)) |
| Toolkit installs its own provider | Attach to the existing TracerProvider | ADOT owns it in AgentCore ([ADR-0002](docs/adr/0002-attach-to-existing-tracer-provider.md)) |

## Phases

### v0.0: Research and architecture ✅
Omni, Strands, botocore/Bedrock, AgentCore, semconv and Application Signals research. Fixtures captured
from Strands 1.68.0 and botocore 0.66b2 with contract tests. Competitor comparison. Convention target
pinned. ADRs 0001–0007. Monorepo scaffold and CI.

### v0.1: GenAI telemetry reconciliation, validation and redaction ✅ (released as 0.1.0, 2026-11-28)
OTLP JSON loader. Mapping engine for `otel-genai@0.1.0`. Cross-span and `omni` validation. Weaver
conformance bridge. `telemetry validate | normalize | inspect`. In-process `SpanProcessor`. Redactor.
`session.id` root enrichment. OTTL generation for Collector mode. Read-only `doctor`.
Works entirely on local fixtures. Backlog V-01–V-15, all done.
Start at the [quickstart](docs/quickstart.md).

### v0.2: Bedrock Guardrails, Knowledge Bases and AgentCore ✅ (released as 0.2.0, 2026-11-29)
Guardrail and Knowledge Base attributes for ApplyGuardrail, Retrieve and RetrieveAndGenerate, and
Converse guardrail metadata, via hooks chained onto botocore instrumentation. Versioned cost
estimates from the AWS Price List. Error classification. AgentCore correlation checks and
`doctor agentcore`. Failure taxonomy v1 with `telemetry diagnose`. Content-free tool-argument
fingerprints (V-16). Backlog B-01–B-05, A-01–A-02, all done.

### v0.3: Export and interoperability ✅ (released as 0.3.0, 2026-11-30)
CloudWatch OTLP reference deployments: in-process (`cloudwatch_span_exporter()`, SigV4 or X-Ray API
key) and Collector. Multi-backend routing (CloudWatch, Langfuse, Datadog, Tempo, Jaeger) through
generated Collector configs with content redaction before every exporter. `telemetry send`.
TypeScript SDK on npm, driven by the same mapping files and tested against golden outputs of the
Python pipeline ([ADR-0008](docs/adr/0008-collector-routing-and-shared-mappings.md)). Backlog
E-01–E-06, T-01–T-07, all done.

### v0.4: Agentic behavioural observability ✅ (released as 0.4.0, 2026-12-06)
Deterministic rules over completed traces: loops (the `tool_loop` fixture), retry amplification,
tool-call amplification, fan-out, stagnation, timeouts. Concurrency-aware execution profiling. Trace
reconstruction. AI-aware tail-sampling policies for the Collector. Python and TypeScript completed-trace
APIs share content-free report goldens. `telemetry analyze` supports strict checks and redacted
sampling annotations; `collector config --tail-sampling` adds opt-in policies. See the
[behavioral guide](docs/behavior.md) and [ADR-0009](docs/adr/0009-completed-trace-behavior.md).
Backlog O-01–O-07, all done. Streaming export-path analysis remains out of scope for this release.

### v0.5: Chaos engineering observability ✅ (released as 0.5.0, 2026-12-08)
Versioned experiment metadata and span-attribute schemas, explicit offline correlation, baseline vs
fault p95/failure-rate comparison, and sampled recovery with consecutive healthy request evidence.
Python and TypeScript APIs share synthetic fault-case goldens; `telemetry compare` supports strict
checks and redacted annotated OTLP. Mock example and metadata adaptation guidance for existing FIS
and Chaos Toolkit experiments; no fault executor or live calls. See the [chaos guide](docs/chaos.md)
and [ADR-0010](docs/adr/0010-offline-chaos-comparison.md). Backlog C-01–C-06, all done.

### v0.6: SRE and operational reliability ✅ (released as 0.6.0, 2026-12-12)
Explicit task/tool outcome and execution-latency good/total/unknown counters, OTel metric emission,
generation of scoped Application Signals request-based SLO definitions, and fail-closed offline CI
gates. Python and TypeScript share nine synthetic case goldens; generated requests are checked
against the botocore API model without AWS calls. See the [reliability guide](docs/reliability.md)
and [ADR-0011](docs/adr/0011-explicit-outcome-reliability.md). Backlog R-01–R-06, all done.
The caller owns complete unsampled execution assembly, once-only delivery and metrics export;
Application Signals owns production rolling compliance, error budgets and burn rates.

### v1.0: Production-ready ✅ (1.0.0, 2026-12-14)
Stable package-root Python and TypeScript APIs with reviewed compatibility guards and migration
policy. Pinned multi-stage nonroot Collector image with real-config and Jaeger CI checks, GHCR
publication, SBOM and provenance. Python wheel isolation and Node 20/22/24 checks; dependency
and image audits, CodeQL and Dependabot. Fail-closed privacy hardening. Reproducible export-path
benchmarks in both languages. Production operations, rollout/rollback guidance, three reference
architectures and an offline API-validated private ECS task template. See the
[production guide](docs/production.md), [API contract](docs/api-stability.md) and
[ADR-0012](docs/adr/0012-stable-production-release.md).

Live AWS validation, workload-level latency targets, universal secret detection, multi-architecture
image publication and previously deferred feature enhancements are not claimed by this milestone.

## Out of scope
Proprietary backend, standalone dashboard, agent framework, MCP gateway, inference platform, chaos
platform, SaaS, and re-implementing Omni topology, evaluators, RED metrics, or Application Signals
SLO tracking.
