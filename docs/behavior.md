# Behavioral observability (v0.4)

Analyze completed OTLP/JSON traces locally, without models or AWS access. Reports contain trace
and span IDs, graph edges, timing and counts; no span names, content, fingerprints or error text.

```bash
A=packages/python/.venv/bin/agentic-observability-aws
$A telemetry analyze tests/fixtures/strands/1.68.0/default/tool_loop.json
$A telemetry analyze tests/fixtures/strands/1.68.0/default/tool_loop.json --format json
$A telemetry analyze tests/fixtures/strands/1.68.0/default/tool_loop.json --strict
```

The fixture produces `BEHAVIOR-TOOL-LOOP` (period 1, five repetitions) and
`BEHAVIOR-STAGNATION`. `--strict` exits 1 for findings or invalid structure/timestamps, 0 for a
clean report and 2 for invalid input/options. Several files are merged by trace ID before analysis.
Use the existing `telemetry validate` for ID/schema, content and AWS endpoint checks.

## Rules and thresholds

Rules run within the nearest ancestor agent invocation; without one, within the direct parent.
This joins Strands' event-loop cycles while separating nested agents. Calls are ordered by
start timestamp and span ID, making input order irrelevant.

| Finding | Evidence | Default option |
|---|---|---|
| `BEHAVIOR-TOOL-LOOP` | Contiguous sequential tool-call signatures repeat with period 1–4; signature is tool name + argument fingerprint | `--repeat-threshold 3` repetitions |
| `BEHAVIOR-STAGNATION` | Period-1 loop: unchanged arguments to the same tool | Same repetition threshold |
| `BEHAVIOR-RETRY-AMPLIFICATION` | Sequential attempts to the same operation/target, each preceding attempt has ERROR status; tools also require identical argument fingerprints | `--retry-threshold 3` attempts, including final success if present |
| `BEHAVIOR-TOOL-AMPLIFICATION` | Both absolute tool-call count and tool/model-call ratio reach their thresholds | `--tool-call-threshold 10`, `--tools-per-model-threshold 5` |
| `BEHAVIOR-FAN-OUT` | Peak overlapping model/tool/child-agent work within an agent scope | `--fan-out-threshold 8` |
| `BEHAVIOR-TIMEOUT` | Failed span classified as timeout by the shared `error-classes@1` table | Error type or HTTP status, not elapsed time |
| `BEHAVIOR-SLOW-SPAN` | Individual span duration meets threshold | `--slow-span-ms 30000` |

Findings are warnings and describe patterns. Repeated polling can be intentional; repeated
arguments do not prove lack of task progress. Model retries group by operation and model, so
repeated model calls following errors are a retry-like heuristic, without inspecting prompts.
Parallel calls do not form sequential loops or retries. Missing tool arguments/fingerprints do
not count as equal. At most one loop/stagnation pair is reported per scope, choosing the shortest
period, then earliest occurrence. Tool-call amplification requires at least one model call.

Thresholds are configurable positive finite numbers; count thresholds must be integers ≥ 2.
No changes are made to telemetry by analysis. `configure()` continues processing streaming spans
without completed-trace buffering or behavioral analysis.

## Python and TypeScript APIs

```python
from agentic_observability_aws import BehaviorOptions, analyze_behavior, load_otlp_json

batch = load_otlp_json("completed-traces.json")
report = analyze_behavior(batch, BehaviorOptions(repeat_threshold=4, slow_span_ms=60_000))
```

```typescript
import { readFileSync } from "node:fs";
import { analyzeBehavior, otlpJson } from "agentic-observability-aws";

const batch = otlpJson.parse(readFileSync("completed-traces.json", "utf8"));
const report = analyzeBehavior(batch, { repeat_threshold: 4, slow_span_ms: 60_000 });
```

Python `profile_trace(spans)` / `reconstruct_trace(spans)` and TypeScript
`profileTrace(spans)` / `reconstructTrace(spans)` accept the spans of **one trace**. The combined
analysis API groups a batch by trace automatically. Its JSON schema is versioned as `1.0`.

## Profile and reconstruction

Each report includes a deterministic timeline with nanosecond start offsets, duration and self
time, plus:

- `wall_ns`: earliest valid start through latest valid end.
- `work_ns`: sum of valid leaf-span durations, which can exceed wall time.
- `active_ns`: union of valid leaf intervals; simultaneous work counts once.
- `uncovered_ns`: wall time outside leaf intervals, not a measurement of CPU idle time.
- `peak_concurrency`: maximum overlapping leaf intervals; touching endpoints do not overlap.
- `self_ns`: span duration minus the union of direct-child intervals clipped to its boundaries.

A zero-duration span is valid but contributes no active time. Missing/reversed timestamps are
listed and excluded from profiling; behavioral rules are skipped for that trace. TypeScript
keeps absolute timestamps as bigint internally, converts report durations/offsets to JavaScript
numbers, and has integer nanosecond precision for durations below `Number.MAX_SAFE_INTEGER`
(about 104 days).

The graph records roots, parent edges and cross-trace span links, duplicate IDs, cycles, spans
whose parents are absent, and children extending beyond parent time boundaries. Missing parents
can be remote boundaries or missing data; the report cannot establish completeness. Duplicate
IDs or cycles set `structure_valid=false` and suppress behavioral rules. Profiling for malformed
structure is diagnostic only. No inferred service names or invented causal edges are added.

## Tail sampling

Generate a complete Collector config with the existing backend options:

```bash
$A collector config --backend tempo --tail-sampling
$A collector config --backend cloudwatch --backend jaeger --tail-sampling --write ai-sampling.yaml
```

A [generated Tempo reference](../collector/config/ai-tail-sampling.yaml) is checked in.
The processors run memory limiter → normalization → content redaction → tail sampling → batch.
Policies are ORed: keep ERROR status, traces longer than 30 seconds, explicit behavioral anomaly
flags, a span with estimated cost ≥ $0.05, and a 10% baseline. Cost is per span, not a trace sum;
only already-enriched cost attributes are evaluated. Costs are estimates, not billing records.

For offline replay, write redacted spans carrying root anomaly flags:

```bash
$A telemetry analyze tests/fixtures/strands/1.68.0/default/tool_loop.json \
  --annotated-output annotated.json
$A telemetry send annotated.json --endpoint http://localhost:4318 --retime
```

Python `annotate_behavior(batch)` and TypeScript `annotateBehavior(batch)` explicitly set
`agentic_observability_aws.behavior.anomaly` on each true root. Call them only after assembling
complete traces, then use the existing redaction/export path. Reanalysis clears stale root flags.
Remote-parent roots are not synthesized. The Collector cannot infer loops from unannotated
spans; error, latency, cost and baseline policies still apply.

The reference holds up to 50,000 traces, waits 60 seconds, and caches sampled and non-sampled
decisions (100,000 IDs each). Tune these defaults for trace duration, rate and memory; they are
counts, not a byte limit or a guarantee that late spans survive. Route **every span of a trace
to the same Collector instance**. Upstream head sampling can already have discarded evidence.
See the [Collector-contrib 0.166.0 tail-sampling contract](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.166.0/processor/tailsamplingprocessor/README.md)
and [ADR-0009](adr/0009-completed-trace-behavior.md).

## Verification

Both SDKs reproduce the same content-free reports for every captured fixture, before and after
redaction (`tests/golden/behavior@1`). Python tests cover concurrency, retry/loop boundaries,
cyclic/deep/duplicate traces and CLI annotation. The integration suite runs the pinned Collector
and checks actual error, latency, boolean anomaly, fractional-cost and baseline decisions.

```bash
packages/python/.venv/bin/python tests/golden/behavior.py --check
(cd packages/python && AOA_INTEGRATION=1 uv run pytest -m integration)
(cd packages/typescript && npm test)
```
