# Chaos engineering observability

v0.5 compares completed request traces before, during and after a fault. It correlates experiments
run by mocks or existing chaos tools; it never executes faults. Start with the offline example:

```bash
A=packages/python/.venv/bin/agentic-observability-aws
$A telemetry compare examples/chaos/mock-traces.json --experiment examples/chaos/experiment.json
$A telemetry compare examples/chaos/mock-traces.json --experiment examples/chaos/experiment.json --format json
```

The synthetic timeout example has three successful baseline requests (100 ms p95), three failed
fault requests (500 ms p95), then three successful recovery requests (100 ms p95). Expected output:
400% p95 latency increase, 100 percentage-point failure-rate increase, and recovery observed 100 ms
after the fault window ends, confirmed by three consecutive healthy requests.

## Metadata and correlation

[experiment.schema.json](../specifications/telemetry-schemas/experiment.schema.json) validates the
metadata JSON. Required fields are `schema_version: "1.0"`, `id`, `tool`, `fault`, `service_name`,
`baseline`, `experiment` and `recovery`. Each window has `start_unix_nano` and `end_unix_nano` as
positive uint64 **strings**. Windows must be ordered and nonoverlapping; gaps are permitted.
See the [example](../examples/chaos/experiment.json). Labels must be non-sensitive, 1–128-character
ASCII tokens, beginning with an alphanumeric character, followed by alphanumerics or `_.:/-`.
No descriptions, payloads, shell commands or arbitrary tags are accepted.

Tools: `mock`, `aws-fis`, `chaos-toolkit`, `other`. Faults: `latency`, `timeout`, `throttling`,
`tool_error`, `unavailable`, `retrieval_empty`, `guardrail_blocked`, `other`. These are toolkit enums,
not upstream AWS or OpenTelemetry semantic conventions.

Only roots whose resource `service.name` equals `service_name` are selected. A request must start
in `[start, end)` and finish at or before the end. Boundary-crossing requests are excluded rather
than assigned to the phase where they began. Count one root per trace, with valid parentage and
timestamps, no missing parents and no duplicate IDs. Distributed child services are allowed.
Missing roots, multiple roots, malformed traces, service mismatches, outside-window requests and
conflicting existing annotations are counted in `excluded_traces`; they do not disappear silently.

## SDK APIs and annotations

```python
import json
from pathlib import Path
from agentic_observability_aws import (
    Experiment, ResilienceOptions, compare_experiment, annotate_experiment, load_otlp_json,
)

experiment = Experiment.model_validate_json(Path("examples/chaos/experiment.json").read_text())
batch = load_otlp_json("examples/chaos/mock-traces.json")
report = compare_experiment(batch, experiment, ResilienceOptions(min_samples=3))  # pure
annotation_summary = annotate_experiment(batch, experiment)  # explicit mutation, no redaction
```

```typescript
import { readFileSync } from "node:fs";
import { otlpJson, parseExperiment, compareExperiment, annotateExperiment } from "agentic-observability-aws";

const experiment = parseExperiment(JSON.parse(readFileSync("examples/chaos/experiment.json", "utf8")));
const batch = otlpJson.parse(readFileSync("examples/chaos/mock-traces.json", "utf8"));
const report = compareExperiment(batch, experiment, { min_samples: 3 });
const annotationSummary = annotateExperiment(batch, experiment);
```

Both annotators add `agentic_observability_aws.experiment.` fields on every span of each selected
trace: `schema_version`, `id`, `tool`, `fault`, `phase`. Their types and values are defined by
[experiment-attributes.schema.json](../specifications/telemetry-schemas/experiment-attributes.schema.json).
They are idempotent for the same experiment and preserve conflicts. Analyze one experiment at a
time; an existing different experiment annotation is a conflict even if time windows overlap.
`annotate_experiment` does not remove content. To write exportable annotated traces through the
normal reconciliation/redaction pipeline:

```bash
$A telemetry compare examples/chaos/mock-traces.json --experiment examples/chaos/experiment.json \
  --annotated-output annotated.json
```

## Metrics and thresholds

Each phase reports request counts, succeeded/failed/unknown counts, known-outcome failure rate
(`failed / (succeeded + failed)`), and nearest-rank p50/p95 latency in milliseconds. Root OK is
success, ERROR is failure, UNSET is unknown. Recovered child failures do not fail an OK root.
These are technical request outcomes; they do not evaluate answer quality or guardrail correctness.

Baseline and fault each require `min_samples` (default 3) and zero unknown outcomes. Otherwise the
comparison is `insufficient_data`, with null deltas and null `degraded`. Degradation is either p95
above `baseline * 1.2` (default `latency_tolerance_pct=20`) or failure-rate increase above zero
percentage points (default `failure_tolerance_pp=0`). Threshold equality is tolerated. Relative p95
change is null for a zero baseline and positive fault latency; degradation is still true.

Recovery status is `recovered`, `not_observed`, `insufficient_data` or `not_needed` (no observed
degradation). After degradation, at least `recovery_consecutive` (default 3) trailing successful
requests must have latency within the same baseline p95 tolerance. Slow, failed or unknown requests
reset the run. Equal-time completions must all be healthy. `time_to_recovery_ms` is the elapsed
time from fault-window end to the first completion in the final qualifying run; null until the
whole run confirms it. It includes gaps before recovery observations. `stable_samples` counts
that trailing run. A late relapse invalidates a previously observed run. Sparse observations do
not establish that the system was continuously healthy between requests.

All four options are supported by both SDKs and CLI (`--min-samples`, `--recovery-consecutive`,
`--latency-tolerance-pct`, `--failure-tolerance-pp`). Sample thresholds must be integers from 1 to
1,000,000; tolerances finite numbers from 0 to 100. `--strict` exits 1 for observed degradation,
insufficient comparison evidence or any excluded traces, even if later recovery is observed.
Invalid metadata/options/input exits 2. Default report-only mode exits 0.

## Using existing chaos tools

For [AWS FIS](https://docs.aws.amazon.com/fis/latest/userguide/monitoring-logging.html), obtain the
experiment identifier and relevant action timestamps from your existing experiment logs. Set
`tool: "aws-fis"`, use a sanitized experiment ID, map the actual injected condition to a fault enum,
and choose the fault-active window from the relevant action boundaries. Do not assume experiment
completion or stopped state proves application recovery. Export completed, unsampled traces covering
all three windows; supply the observed application root service name. No AWS credentials or SDK
calls are needed by this comparison. v0.5 does not automatically parse FIS logs.

For [Chaos Toolkit](https://chaostoolkit.org/reference/api/experiment/), choose windows around your
method's actions and recovery probes, set `tool: "chaos-toolkit"`, and adapt its result metadata to
the same schema. A rollback completing is separate from healthy request evidence. v0.5 does not
run the method or automatically parse its journal. The [mock example](../examples/chaos/README.md)
is runnable without either tool.

Compare the same workload, version, model, traffic mix, concurrency and instrumentation in all
phases. Exclude unrelated experiments when assembling the input. Head/tail sampling, lost spans,
clock skew and absent explicit OK outcomes can make comparisons incomplete or biased. No statistical
significance, causal attribution, continuous availability or production SLO compliance is claimed.
See [ADR-0010](adr/0010-offline-chaos-comparison.md) for the contract and evidence.
