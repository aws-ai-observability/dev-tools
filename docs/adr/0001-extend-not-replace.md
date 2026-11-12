# ADR-0001: Extend native AWS/OTel telemetry; do not re-instrument

Status: Accepted. Date: 2026-11-27.

## Context
Strands 1.68.0 emits agent, cycle, chat and tool spans natively. `opentelemetry-instrumentation-botocore`
0.66b2 traces Bedrock `Converse`, `ConverseStream`, `InvokeModel` and `InvokeModelWithResponseStream`.
ADOT auto-instruments agents in AgentCore. OpenInference ships a Strands span processor. See the
[Phase 0 report](../research/phase-0-report.md) §2.

## Decision
The toolkit does not create spans for operations that upstream instrumentation covers. It processes
existing spans (reconcile, validate, redact, enrich, derive metrics). New instrumentation is limited to
the operations the fixtures show have no GenAI telemetry: Bedrock `ApplyGuardrail`, `Retrieve` and
`RetrieveAndGenerate`, plus guardrail metadata on `Converse`. It enriches the existing botocore span
rather than creating a second one.

## Consequences
- No duplicate spans by construction.
- Upstream changes are caught by fixture contract tests pinned per upstream version
  (`packages/python/tests/test_fixture_contracts.py`).
