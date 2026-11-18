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

## 1. Decisions

| # | Decision | Basis |
|---|---|---|
| D1 | **v0.1 = GenAI telemetry reconciliation, cross-span validation and fail-closed redaction.** | §3 gaps |
| D2 | Target **semantic-conventions-genai v0.1.0** on core semconv **v1.45.0**. | §2.5 |
| D3 | **Per-span conformance is delegated to OTel Weaver `live-check`** (v0.28.0). The toolkit implements cross-span, source-specific and AWS-limit rules only. | §4 |
| D4 | No Omni exporter. Use the CloudWatch OTLP endpoints, plus an `omni` validation profile. | §2.1, [ADR-0005](../adr/0005-omni-via-cloudwatch-otlp.md) |
| D5 | Bedrock instrumentation is added only for **ApplyGuardrail, Retrieve, RetrieveAndGenerate** and Converse guardrail metadata. Converse and InvokeModel stay with botocore. | §2.3 |
| D6 | Redaction covers span **events** and **exception stack traces**, not just attributes, and detects patterns inside values. | §2.2, §4 |
| D7 | SLOs are **CloudWatch Application Signals request-based SLOs** fed by toolkit-emitted good/total metrics. The toolkit generates SLO definitions and does not compute compliance itself. | §2.6, [ADR-0006](../adr/0006-slos-via-application-signals.md) |
| D8 | OpenInference output reuses `openinference-instrumentation-strands-agents`. | §4 |
| D9 | Package name `agentic-observability-aws` (PyPI, npm); repository `github.com/aws-ai-observability/dev-tools`. AWS appears as a "for AWS" suffix, not an `aws-` prefix, so the package is not mistaken for an official Amazon package. | §5 |

## 2. Findings by technology

### 2.1 Amazon CloudWatch Omni

- GA in September 2026; 11 Regions since October 2026; Azure platform telemetry since November 2026
  ([launch](https://aws.amazon.com/about-aws/whats-new/2026/09/amazon-cloudwatch-omni-ai/),
  [Regions](https://aws.amazon.com/about-aws/whats-new/2026/10/amazon-cloudwatch-omni-8-regions/),
  [Azure](https://aws.amazon.com/about-aws/whats-new/2026/11/amazon-cloudwatch-omni-microsoft-azure/)).
- Omni is "an interface and set of workflows built on Amazon CloudWatch" that reads existing CloudWatch
  data stores. There is no separate ingestion API
  ([docs](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/cloudwatch-omni.html)).
- Ingestion uses the CloudWatch OTLP endpoints: `https://xray.<region>.amazonaws.com/v1/traces` and
  `https://logs.<region>.amazonaws.com/v1/logs`. They accept HTTP only, OTLP 1.x, binary or JSON,
  gzip or no compression, with SigV4 or bearer-token auth. Trace limits: 5 MB uncompressed per
  request, 10,000 spans per request, 200 KB per span, 16 KB per resource+scope, and timestamps
  between 14 days in the past and 2 hours in the future
  ([limits](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-OTLPEndpoint.html)).
- Sessions are grouped **only** by `session.id` on the root span of each turn. `gen_ai.conversation.id`
  is not used for grouping
  ([sessions](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-agent-sessions.html)).
- Native features: topology discovery, RED metrics, NL→SQL/PromQL, the Omni agent, DevOps Agent
  investigations, alerts, online and offline evaluators, and an IDE extension.
- Omni "does not automatically detect or redact personally identifiable information". Its guidance
  layers ADOT `AWS_REDACT_SPAN_ATTRIBUTES` (span attributes, by name, wildcards), OpenInference hide
  flags, Collector processors, and CloudWatch Logs data-protection policies, which apply to log groups
  and not to traces
  ([data protection](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-data-protection.html),
  [enterprise practices](https://aws.amazon.com/blogs/mt/best-practices-for-deploying-amazon-cloudwatch-omni-at-enterprise-scale/)).

