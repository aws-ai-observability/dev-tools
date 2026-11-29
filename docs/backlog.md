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

Follow-ups (not yet scheduled):

| ID | Item | Why |
|---|---|---|
| V-16 | Keep a content-free fingerprint of tool arguments through redaction | Redaction removes the arguments `TOOL-REPEATED-IDENTICAL-CALL` compares, so loop findings need raw input today |
| V-17 | Faster detector pass (one combined regex, or skip known-safe attributes) | Detectors are most of the default-policy cost ([benchmark](../benchmarks/README.md)) |
| V-18 | Capture a fixture of Strands `BedrockModel` + botocore in one trace | `child_provider` derivation is tested with a synthetic child span only |
| V-19 | Collector-mode content redaction (OTTL for content attributes; event removal) | Collector mode currently reconciles names but does not redact |

## v0.2: Bedrock gaps and AgentCore

| ID | Item |
|---|---|
| B-01 | `ApplyGuardrail` enrichment: guardrail ID and version, source, action, policy unit usage |
| B-02 | `Retrieve` / `RetrieveAndGenerate` enrichment as `gen_ai.retrieval` spans: knowledge-base ID, result count, top score, `gen_ai.retrieval.top_k` |
| B-03 | `Converse` guardrail metadata (`guardrailConfig` ID and version, intervention flag) on the existing botocore span |
| B-04 | Versioned Bedrock price table + cost estimate attribute `agentic_observability_aws.cost.estimate_usd` (labelled estimate, includes price-table version) |
| B-05 | Error classification: throttling, timeout, validation, service, guardrail-blocked |
| A-01 | AgentCore correlation checks: `session.id` baggage present, `AgentCore.Runtime.Invoke` parenting |
| A-02 | Failure taxonomy v1 (infrastructure / model / agent / tool / memory / unknown) with evidence and confidence |

## v0.3 onwards

See [ROADMAP.md](../ROADMAP.md): export and routing (v0.3), behavioural rules (v0.4), chaos
observability (v0.5), SLI counters and Application Signals SLO generation (v0.6, ADR-0006).
