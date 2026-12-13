# Reliability models

- [`error-classes@1`](error-classes@1.yaml) (v0.2): throttling / timeout / access_denied / validation /
  service / guardrail_blocked / other, from error types, HTTP status and guardrail signals.
- [`failure-taxonomy@1`](failure-taxonomy@1.yaml) (v0.2): infrastructure / model / agent / tool / memory / unknown,
  each failing trace with its evidence and a confidence level.
- [Agent SLIs](../../docs/reliability.md) (v0.6): explicit task/tool outcome and latency
  good/total/unknown counters, scoped Application Signals SLO request generation and offline gates
  ([ADR-0011](../../docs/adr/0011-explicit-outcome-reliability.md)).
