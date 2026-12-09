# ADR-0010: Offline chaos correlation and sampled resilience

Status: accepted (v0.5)

## Context and evidence

[AWS FIS experiment records](https://docs.aws.amazon.com/fis/latest/APIReference/API_Experiment.html)
provide identifiers and lifecycle timestamps. [FIS experiment logging](https://docs.aws.amazon.com/fis/latest/userguide/monitoring-logging.html)
provides action start/end events. [FIS states](https://docs.aws.amazon.com/fis/latest/userguide/view-experiment-progress.html)
describe execution, not application recovery. [Chaos Toolkit experiments](https://chaostoolkit.org/reference/api/experiment/)
separate actions, steady-state probes and rollbacks. There is no reason to create another fault
executor. The synthetic fixtures in `tests/chaos/cases` provide reproducible evidence for our
comparison rules; they are not captured FIS experiments or claims about actual Bedrock failures.

## Decision

Use explicit, validated metadata with a toolkit-owned experiment ID, tool and fault enums, target
root `service.name`, and three ordered nonoverlapping windows. Positive uint64 nanoseconds are
strings in JSON, preserving precision in JavaScript. Window ordering and uint64 bounds require
semantic checks in addition to the generated JSON Schemas. Schemas ship in both distributions.

Correlation is opt-in and offline. Count one complete trace with exactly one true root as one
request. Reject missing parents, duplicate/invalid IDs, cycles, malformed timestamps and spans
outside their parents. Root service and its entire request interval must fit the selected window.
A request can start at a window start and end exactly at its end, but cannot start at its end.
Cross-window requests are excluded. Existing conflicting experiment attributes on any span exclude
the trace; neither the analyzer nor annotator overwrites them. Reports aggregate exclusion reasons.

Measure nearest-rank p50/p95 request latency and explicit root OK/ERROR outcomes. UNSET is unknown;
child failures can be recovered by an OK root. Baseline and fault phases require minimum sample
counts and no unknown outcomes before comparison. Degradation compares p95 and error rate against
configurable relative latency percent and absolute error percentage-point tolerances. A zero
baseline latency with positive fault latency is degraded but has no finite relative change.

After observed degradation, recovery requires a trailing run of explicit successful recovery
requests within the baseline p95 latency tolerance. A failure, unknown or slow observation resets
the run. A group with equal completion timestamps must be entirely healthy to extend the run.
Recovery time measures from the fault-window end to the first completion in the final qualifying
run. It is reported only once the consecutive sample threshold confirms that run. This is sampled
request evidence, not continuous availability, a task-quality evaluation, MTTR or proof of causality.

Python and TypeScript share report goldens. Analysis is pure; explicit annotation writes only the
five documented toolkit fields. Reports contain aggregate numbers and approved metadata labels,
never request content, span names, exception messages or arbitrary attributes. CLI annotated output
runs the existing normalizer/redactor before writing OTLP. Streaming `configure()` stays unchanged.

## Consequences

Operators select comparable workloads, meaningful windows and sample thresholds. Healthy instrumented
roots must explicitly set OK or be adapted from independently verified outcome evidence; UNSET is
never silently promoted. Full distributed traces are required; service-local partial trace exports
are excluded in v0.5. Timestamp and exporter completeness cannot be inferred from the data alone.
The toolkit neither invokes FIS nor runs Chaos Toolkit, mutates AWS, installs a provider, invokes
models or schedules faults. Live integrations and causal/statistical inference remain future work.
