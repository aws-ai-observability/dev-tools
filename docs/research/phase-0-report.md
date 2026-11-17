# Phase 0 Research Report

Date: 2026-11-27. Scope: what AWS, Strands and OpenTelemetry already provide for agentic-AI
telemetry, where real gaps remain, and the decisions that follow.

Evidence comes from three places:
- **Fixtures**: spans captured from real Strands 1.68.0 and botocore instrumentation 0.66b2, using
  scripted model responses and botocore Stubber (no network, no AWS). See
  [tests/fixtures](../../tests/fixtures/README.md). Each behaviour is pinned by a contract test in
  [test_fixture_contracts.py](../../packages/python/tests/test_fixture_contracts.py).
- **Source**: installed package source of `opentelemetry-instrumentation-botocore` 0.66b2 and
  `strands-agents` 1.68.0.
- **Documentation**: AWS and OpenTelemetry official docs, and vendor docs for competitors (linked inline).

