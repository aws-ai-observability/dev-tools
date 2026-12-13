# ADR-0011: Explicit outcomes and offline reliability gates

Status: Accepted. Date: 2026-12-12. Extends [ADR-0006](0006-slos-via-application-signals.md).

## Context

Span status describes execution, not task quality. Sampled traces bias population counters.
Application Signals already owns request-based compliance, burn rates and error budgets.
Its [CreateServiceLevelObjective API](https://docs.aws.amazon.com/applicationsignals/latest/APIReference/API_CreateServiceLevelObjective.html)
accepts custom total and good Sum metric queries; its
[burn windows](https://docs.aws.amazon.com/applicationsignals/latest/APIReference/API_BurnRateConfiguration.html)
are bounded to 10,080 minutes. No new AWS resources are required to generate these requests.

## Decision

- Toolkit extension booleans `aoa.task.success` on completed task roots and `aoa.tool.success`
  on completed `execute_tool` spans are explicit application/evaluator evidence. Never infer them
  from span status. Task SLIs require an execution to be the trace root; nested agent tasks and
  partial fragments are outside this contract. Outcomes must be booleans, not strings or integers.
- Select one fixed service, agent and environment per config. Count every selected execution in
  total, including unknown outcomes and invalid/missing completion times; unknown is never good.
  Report a separate unknown counter. Out-of-scope spans and nonroot task children are excluded.
- Execution duration is an independent threshold SLI, not a success proxy. Its threshold is an
  integer number of milliseconds and part of the metric name, preventing series collisions.
- Expose stateless completed-batch APIs and OTel counter emission in both SDKs. Caller owns
  execution assembly, once-only delivery, metrics export and export temporality. Duplicate
  `(trace_id, span_id)` pairs in a batch are errors before any metric emission. Cross-batch
  deduplication and instrumentation of sampling paths are not provided.
- Population counters must be emitted from complete executions before sampling. Exporters that
  only see sampled spans cannot produce unbiased SLOs. Do not wire this into the trace exporter.
- A strict flat config describes one SLI/SLO, including exact metric scope, target, minimum evidence,
  rolling window, Sum period and burn windows. This deliberately narrows the original illustrative
  multi-SLO YAML; explicit individual configs are easier to validate and apply independently.
- Offline CI gates fail for unknown evidence or fewer than the required samples. Otherwise compare
  good/total to the target. Reports contain aggregate counts and configured scope only.
- Generate request JSON, with no AWS client or apply command. The caller must ensure exported
  metric names, namespace, dimensions and delta Sum values match the generated queries.

## Consequences

No SLO state store, production burn-rate evaluator, fault executor or deployment. Offline fixture
ratios are deterministic quality checks, not confidence intervals or a production availability claim.
An independent missing-data/unknown alarm is necessary: absent telemetry cannot count itself.
Fixtures and goldens exercise both SDKs; generated requests are validated against botocore's service
model offline. No credentials or live AWS resources are used by these checks.
