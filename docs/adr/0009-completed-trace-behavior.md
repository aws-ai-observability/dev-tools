# ADR-0009: Behavioral analysis over completed traces

Status: accepted (v0.4)

## Context

Strands' captured `tool_loop` fixtures contain five identical tool calls under different
`execute_event_loop_cycle` parents. Direct-sibling checks miss them. The `multi_agent_graph`
fixtures also show that nested agents need separate scopes. Exporter batches may be partial,
arrive out of order or contain parts of many traces. Installing a second buffering processor
would add ordering, memory and shutdown contracts to the SDK's export path.

## Decision

Provide explicit completed-trace APIs in Python and TypeScript, and `telemetry analyze` in the
Python CLI. Group model/tool work by its nearest `invoke_agent` ancestor, falling back to the
direct parent when there is no agent. Do not combine separate agents or traces. Reuse the existing
tool-argument fingerprint before/after redaction; missing arguments never imply identical calls.

Rules describe observed patterns, with configurable thresholds and identifier/count evidence.
Repeated calls and retry-like patterns are heuristics, not proof of incorrect task outcomes.
Reports omit names, prompts, completions, exception text and fingerprints. No model calls,
cloud resources, new tracer provider or streaming buffers are introduced.

Profiling uses interval unions, not summed child durations, for active time and self time.
Trace reconstruction retains parent edges and links separately, reports cycles, duplicate IDs,
missing parents and child intervals outside parents. Invalid IDs/order are not repaired;
cycles, duplicate IDs or invalid timestamps suppress behavioral rules.

An explicit annotation function writes a boolean anomaly flag on true roots for downstream
sampling. CLI annotated output runs the existing normalization/redaction pipeline first. No
behavioral analysis is added to streaming `configure()` or arbitrary export batches.

The Collector's upstream tail-sampling processor handles sampling, after redaction and before
batching. Policies keep error, slow, explicitly flagged and high per-span estimated-cost traces,
plus a probabilistic baseline. Fractional USD thresholds use OTTL: the pinned Collector's
numeric-attribute policy is integer-only. Tests run actual decisions in Collector-contrib 0.166.0.
All spans of each trace must be routed to the same sampler; decision wait and capacity must be
sized for the workload. Collector policies consume flags; they do not implement the loop rules.

## Consequences

Both languages share report schema 1.0 and versioned fixture goldens checked in CI. Original and
redacted fixtures produce the same behavioral reports. SDK users must assemble complete traces
before calling these APIs. Missing parents can indicate remote boundaries or loss, so reports
expose them without pretending to know completeness. Tail sampling cannot recover spans already
removed by head sampling. Profiles describe observed wall time, not CPU use or a causal critical
path; parentage and span links alone cannot establish the latter.
