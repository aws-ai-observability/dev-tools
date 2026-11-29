# Reliability models

- [`error-classes@1`](error-classes@1.yaml) (v0.2): throttling / timeout / access_denied / validation /
  service / guardrail_blocked / other, from error types, HTTP status and guardrail signals.
- [`failure-taxonomy@1`](failure-taxonomy@1.yaml) (v0.2): infrastructure / model / agent / tool / memory / unknown,
  each failing trace with its evidence and a confidence level.
- `agent-slis` (v0.6): good/total counter definitions that feed CloudWatch Application Signals
  request-based SLOs ([ADR-0006](../../docs/adr/0006-slos-via-application-signals.md)).
