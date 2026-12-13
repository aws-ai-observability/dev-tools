# SRE and operational reliability

v0.6 adds explicit outcome SLI counters, offline CI gates and generated CloudWatch Application
Signals request-based SLO definitions. Python and TypeScript share fixture report and SLO goldens.
See [ADR-0011](adr/0011-explicit-outcome-reliability.md) for the evidence contract.

## Record evidence

Set `aoa.task.success` to an actual boolean on a completed task's trace root. The application or an
external evaluator decides task success. Set `aoa.tool.success` on `execute_tool` spans to record
explicit tool outcomes. These are toolkit extensions, not standard OTel attributes. Status OK or
UNSET never substitutes for an outcome; retries are separate tool attempts. Nested agent tasks do
not become additional task requests. A task must be the trace root for this API.

All selected spans must carry `gen_ai.agent.name`; their resource must carry `service.name` and
`deployment.environment.name`. Only the exact configured scope is selected. Do not put request,
user, session, model or tool IDs into these dimension values. Use a small fixed deployment inventory.
The report includes only aggregates and this configured scope, never span names or payloads.

Every selected request contributes to total. Missing/nonboolean outcomes or invalid completion
times also increment unknown and contribute no good requests. Unknowns therefore consume error
budget and make offline gates insufficient. In latency mode, completed durations at or below the
threshold are good independently of task success; missing/invalid duration is unknown.

## Generate counters and gate CI

From the repository root, with the Python development environment installed:

```bash
A=packages/python/.venv/bin/agentic-observability-aws
$A reliability counters examples/reliability/requests.json --config examples/reliability/task-success.yaml
$A reliability gate examples/reliability/requests.json --config examples/reliability/task-success.yaml
$A reliability slo --config examples/reliability/task-success.yaml > slo.json
```

The example is synthetic, contains three explicit successful tasks and uses no network. `gate`
exits 0 for pass, 1 for a failed target or insufficient evidence, and 2 for invalid input/config.
A configured target of 0.99 means 99%. `min_samples` defaults to 20; the small example uses 3.
Do not lower it merely to make a real pipeline pass. The gate evaluates only supplied evidence;
provide a representative, complete CI test cohort. It does not enforce the production rolling window.
Duplicate span identities across the supplied files fail instead of inflating the denominator.

One YAML/JSON config describes one SLI. Required keys are `name`, `sli`, `service_name`, `agent_name`
and `environment`. Unknown keys and wrong types fail validation. Supported SLIs:

| SLI | Good evidence | Metric prefix |
|---|---|---|
| `agent.task.success_rate` | Root `aoa.task.success: true` | `agent.task` |
| `agent.tool.success_rate` | `execute_tool` `aoa.tool.success: true` | `agent.tool` |
| `agent.execution.duration` | Root duration ≤ `threshold_ms` | `agent.execution.duration.le_<threshold>ms` |

Duration requires positive integer `threshold_ms` (up to 1,000,000,000); other SLIs reject it.
Other optional keys: `namespace` (default `AgenticObservability`), `target` (default 0.99),
`window_days` (1–30, default 30), `period_seconds` (multiples of 60, up to 3600, default 60),
`min_samples` (positive integer), and `burn_rate_windows_minutes` (default `[60]`, at most ten
unique windows, each ≤ 10,080 minutes and within the SLO interval). The bundled
[JSON Schema](../specifications/telemetry-schemas/reliability-config.schema.json) describes the shape;
SDK validation additionally checks conditional threshold and burn-window constraints.

## Use the SDK APIs

```python
import agentic_observability_aws as aoa
from opentelemetry import metrics

config = aoa.ReliabilityConfig(
    name="task-success", sli="agent.task.success_rate",
    service_name="checkout", agent_name="checkout", environment="production",
)
# batch is a complete, unsampled TraceBatch, assembled by your application.
# Call once per execution, before trace sampling. The caller owns MeterProvider/export.
# aoa.emit_sli_counters(batch, config, metrics.get_meter("checkout.reliability"))
slo_request = aoa.application_signals_slo(config)
```

```typescript
import { parseReliabilityConfig, sliCounters, evaluateGate, applicationSignalsSlo,
  emitSliCounters } from "agentic-observability-aws";
const config = parseReliabilityConfig({name: "task-success", sli: "agent.task.success_rate",
  service_name: "checkout", agent_name: "checkout", environment: "production"});
// sliCounters(batch, config); evaluateGate(batch, config);
// emitSliCounters(batch, config, yourMeter);
const request = applicationSignalsSlo(config);
```

Both emit APIs add monotonic `.good`, `.total`, `.unknown` counters in `{request}` units. They
validate the whole batch before emitting. They have no persistent deduplication cache: replaying a
batch emits again. They do not assemble traces, flush metrics or install a MeterProvider.
Python `sli_counters()` / `evaluate_gate()` and TypeScript `sliCounters()` / `evaluateGate()` are pure.

## Connect to Application Signals

The generated JSON is a
[CreateServiceLevelObjective request](https://docs.aws.amazon.com/applicationsignals/latest/APIReference/API_CreateServiceLevelObjective.html)
with `TotalRequestCountMetric`, `GoodCountMetric`, Sum statistics, the three exact dimensions,
a rolling Goal and burn-rate configurations. It never applies resources. After reviewing it and
configuring metrics export, an operator can apply it separately using AWS tooling.

Export metric increments as delta Sum values into the configured CloudWatch namespace with the
exact generated metric names and dimensions. Preserve zero-good points in intervals where all
requests fail. Do not repeatedly export cumulative totals as new Sum samples; doing so double
counts. OTel SDK/exporter name normalization, added resource dimensions and namespace defaults may
change the CloudWatch series: verify actual series against the request before applying it. The
trace-only Collector reference configs do not export these metrics automatically.

Counter emission must see every execution before sampling. Replaying sampled OTLP files is useful
for CI but cannot reconstruct population SLIs. Monitor `.unknown` and metric freshness separately;
no traffic, collector outages and absent agent dimensions cannot be declared healthy from missing
measurements. Application Signals owns rolling compliance, error budgets and burn-rate calculations.
The gate's `allowed_bad_requests` and `observed_bad_requests` describe only the supplied cohort.
