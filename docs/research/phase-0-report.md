# Phase 0 Research Report

Date: 2026-11-27. Scope: what AWS, Strands and OpenTelemetry already provide for agentic-AI
telemetry, where the toolkit adds value, and the decisions that follow.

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
| D1 | **v0.1 = GenAI telemetry reconciliation, cross-span validation and fail-closed redaction.** | §3 |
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

### 2.2 Strands Agents SDK 1.68.0 (from fixtures)

Span tree for one agent turn (identical in both modes):

```text
invoke_agent <name>                 INTERNAL   usage = Σ child chat spans
├── execute_event_loop_cycle        INTERNAL
│   ├── chat                        INTERNAL   gen_ai.request.model, usage, gen_ai.server.request.duration
│   └── execute_tool <tool>         INTERNAL   gen_ai.tool.{name,call.id,status,description,json_schema}
└── execute_event_loop_cycle        INTERNAL   event_loop.parent_cycle_id links cycles
    └── chat
```

Graphs add an `invoke_graph` root span (CLIENT kind) above the agents.

| Observation | default | gen_ai_latest_experimental | Consequence |
|---|---|---|---|
| Provider attribute | `gen_ai.system=strands-agents` | `gen_ai.provider.name=strands-agents` | Framework name is reported as the provider: rule `drop-framework-as-provider` |
| `gen_ai.usage.prompt_tokens` / `completion_tokens` (deprecated) | emitted | **still emitted** | rename rules |
| Cache tokens | new + legacy aliases | `cache_creation.input_tokens` (pre-v0.1.0 name) | rename to `cache_write.input_tokens` |
| Agent-span usage | sum of chat spans (470 = 210 + 260) | same | double-counting in summing backends: rule `agent-span-usage-not-additive` |
| Message content | span **events** (`gen_ai.user.message`, `gen_ai.choice`, …) | `gen_ai.client.inference.operation.details` events + `gen_ai.tool.call.arguments` / `.result` **attributes** | captured **with no opt-in**: redaction must cover events and attributes |
| Tool failure | ERROR status, `gen_ai.tool.status=error`, `exception` event with full stack trace | same | stack traces can carry paths and values: redaction scope |
| `session.id` | only when passed through `trace_attributes` | same | a plain `Agent` emits none |
| Graph root `invoke_graph` | no `session.id`, CLIENT kind | same | Omni cannot group multi-agent turns: `omni` profile finding + enricher propagates `session.id` to the root |
| Span kinds | all INTERNAL | all INTERNAL | `chat` is not CLIENT: finding only (not rewritten) |

Strands documents the `gen_ai_usage_on_model_spans_only` opt-in for the double-count issue
([traces](https://strandsagents.com/docs/user-guide/sdk/observability-evaluation/traces/index.md)).
The toolkit's rule applies the same effect to telemetry from apps that did not set it, and in
Collector mode.

### 2.3 Amazon Bedrock: opentelemetry-instrumentation-botocore 0.66b2 (from source and fixtures)

- Extension registry (`extensions/__init__.py`): **only `bedrock-runtime`** has a GenAI extension.
  There is none for `bedrock-agent-runtime`, and the async client (aiobotocore) has no Bedrock
  extension at all.
- `_BedrockRuntimeExtension._HANDLED_OPERATIONS = {Converse, ConverseStream, InvokeModel, InvokeModelWithResponseStream}`.
  InvokeModel request and response parsing is per model family: Titan, Nova, Claude, Command,
  Command R, Llama and Mistral.
- Emits the deprecated `gen_ai.system=aws.bedrock`, and the pre-v0.1.0 histograms
  `gen_ai.client.operation.duration` and `gen_ai.client.token.usage`.
- Content capture is off unless `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true`.
- Fixtures:
  - `Converse` produces `chat <model>` (CLIENT) with request params, `gen_ai.response.finish_reasons`
    and input/output tokens.
  - Throttling sets ERROR status with `error.type=ThrottlingException` and `http.status_code=429`.
  - With a guardrail intervention, `finish_reasons=[guardrail_intervened]` is the **only** guardrail
    signal. The guardrail ID, version and action are absent.
  - **`ApplyGuardrail`, `Retrieve` and `RetrieveAndGenerate` produce generic RPC spans**
    (`rpc.system=aws-api`) with **no `gen_ai.*` attributes**: no knowledge-base ID, result count,
    scores or guardrail action.

### 2.4 Amazon Bedrock AgentCore

- Service-provided metrics exist by default for Agent, Memory, Payments, Gateway, Tools and Policy.
  Spans and logs need enabling for most of them, and Gateway emits spans by default. All of this
  requires CloudWatch Transaction Search
  ([service-provided data](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/observability-service-provided.html)).
- Agent code is instrumented by ADOT (`aws-opentelemetry-distro`, `opentelemetry-instrument`), which
  auto-instruments Strands and Bedrock. Sessions use OTel baggage `session.id`
  ([get started](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/observability-get-started.html)).
- Runtime injects OTel environment variables and an `AgentCore.Runtime.Invoke` span.
  `DISABLE_ADOT_OBSERVABILITY=true` opts out
  ([configure](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/observability-configure.html)).
  Because ADOT owns the tracer provider here, the toolkit attaches to it
  ([ADR-0002](../adr/0002-attach-to-existing-tracer-provider.md)).

### 2.5 OpenTelemetry GenAI semantic conventions

- `open-telemetry/semantic-conventions-genai` **v0.1.0** was released on 2026-11-21: the first standalone
  GenAI release, depending on core **v1.45.0** (2026-11-02).
- In `opentelemetry-semantic-conventions` 0.66b2, the core registry marks GenAI attributes
  "Deprecated: Moved to the OpenTelemetry GenAI semantic conventions repository".
- v0.1.0 breaking changes that the fixtures hit are listed in
  [specifications/semantic-conventions](../../specifications/semantic-conventions/README.md).

### 2.6 CloudWatch Application Signals SLOs

- `CreateServiceLevelObjective` supports SLOs "against any CloudWatch metric or math expression that
  produces a time series". It supports period-based and **request-based** SLOs (good/total requests),
  up to 10 `BurnRateConfigurations`, and error-budget reports
  ([API](https://docs.aws.amazon.com/applicationsignals/latest/APIReference/API_CreateServiceLevelObjective.html)).
- Agent-outcome SLIs (§7.1 of the original spec) therefore map directly to request-based SLOs over
  toolkit-emitted counters, so the native SLO engine covers compliance, burn rate and error budget.

## 3. What the toolkit adds

| Capability | Evidence |
|---|---|
| Reconcile Strands and botocore output to semconv-genai v0.1.0 | §2.2, §2.3; neither source emits v0.1.0 names |
| Cross-span rules: usage double-count, root-span `session.id`, parent integrity, loop patterns | §2.2; Weaver advisors are per-span (`missing_attribute`, `type_mismatch`) |
| AWS-limit rules: span size, batch size, resource+scope size, timestamp window, HTTP protocol | §2.1 |
| Redaction of events, stack traces and in-value patterns, failing closed | §2.2; ADOT redaction works on span attributes by name |
| GenAI spans for Guardrail and Knowledge Base operations | §2.3 |
| Agent-outcome SLI counters + Application Signals SLO generation | §2.6 |
| Behavioural rules, chaos-experiment correlation, failure taxonomy | No equivalent found in §4 |

## 4. Competitor and upstream comparison

Legend: ✅ covered · ◐ partial · ✗ not offered.

| Capability | Strands | botocore OTel | ADOT / AgentCore | Omni | OpenInference / Phoenix | Langfuse | OpenLLMetry | Datadog LLM Obs | Dynatrace GenAI Normalizer | Weaver | **Toolkit** |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Agent / model / tool spans | ✅ | — | ✅ | consumes | ✅ | ✅ | ✅ | ✅ | — | — | reuse |
| Bedrock Converse / InvokeModel spans | — | ✅ | ✅ | consumes | ✅ | ✅ | ✅ | ✅ | — | — | reuse |
| Guardrail / KB retrieval GenAI spans | — | ✗ | ✗ | — | — | — | — | — | — | — | **build** |
| Normalize to OTel GenAI | opt-in flag | — | — | — | — | — | — | accepts ≥1.37 + OpenInference | ✅ from OpenInference / OpenLLMetry (Collector processor) | — | **build** (Strands / botocore → v0.1.0) |
| GenAI → OpenInference | — | — | — | — | ✅ Strands processor | — | — | — | — | — | reuse |
| Per-span convention conformance | — | — | — | — | — | — | — | — | — | ✅ live-check | **reuse Weaver** |
| Cross-span validation | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | **build** |
| Content controls | ✗ (capture on) | on/off flag | attribute-name redaction | none (by design) | hide flags + masking | `mask_otel_spans` (Langfuse SDK only) | on/off (`TRACELOOP_TRACE_CONTENT`) | — | — | — | **build** (events, stack traces, patterns, fail-closed) |
| Topology, RED, evaluators | — | — | ◐ | ✅ | ✅ | ✅ | — | ✅ | — | — | don't build |
| Agent-outcome SLOs | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ◐ | ✗ | ✗ | **build** (via App Signals) |
| Loop / retry-amplification rules | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | **build** |
| Chaos-experiment correlation | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | **build** |

Sources: [OpenInference Strands processor](https://pypi.org/project/openinference-instrumentation-strands-agents/),
[Phoenix masking](https://arize.com/docs/phoenix/tracing/how-to-tracing/advanced/masking-span-attributes),
[Langfuse masking](https://langfuse.com/docs/observability/features/masking),
[Langfuse export-stage masking](https://langfuse.com/changelog/2026-06-16-python-sdk-export-stage-masking),
[OpenLLMetry Bedrock](https://pypi.org/project/opentelemetry-instrumentation-bedrock),
[Datadog OTel GenAI](https://docs.datadoghq.com/llm_observability/instrumentation/otel_instrumentation/),
[Dynatrace GenAI Normalizer](https://community.dynatrace.com/t/lets-learn-about-the-opentelemetry-genai-normalizer/56855),
[Weaver live-check for GenAI](https://opentelemetry.io/blog/2026/agent-harness-genai-instrumentation/).

Positioning: the toolkit is complementary to every column. It feeds cleaner, safer, convention-current
telemetry into any of these backends, and adds the reliability layer none of them provide.

## 5. Name availability (2026-11-27)

`agentic-observability-aws` returned HTTP 404 (free) on PyPI and npm on 2026-11-27. Source lives in the
`aws-ai-observability` GitHub organization, repository `dev-tools`.
