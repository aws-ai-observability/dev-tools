# ADR-0005: Reach CloudWatch Omni through standard CloudWatch OTLP endpoints

Status: Accepted. Date: 2026-11-27.

## Context
Omni (GA September 2026) reads CloudWatch data stores. It has no separate ingestion API. Ingestion is
the CloudWatch OTLP endpoints (HTTP only, SigV4 or bearer token). Omni groups sessions only by
`session.id` on each turn's root span. Fixtures show the Strands graph root span `invoke_graph` has no
`session.id`, and a plain Strands `Agent` emits none.

## Decision
No Omni-specific exporter. The toolkit provides:
1. an `omni` validation profile:
   - `session.id` on every root span,
   - span ≤ 200 KB, ≤ 10,000 spans per batch, ≤ 16 KB per resource+scope, ≤ 5 MB uncompressed request,
   - timestamps within -14 days / +2 hours,
   - HTTP protocol;
2. an enricher rule that copies `session.id` from the first descendant agent span onto a root span
   that lacks it (fixes `invoke_graph`);
3. reference Collector configs using `sigv4auth` to `xray.<region>.amazonaws.com/v1/traces` and
   `logs.<region>.amazonaws.com/v1/logs`;
4. `doctor omni`: endpoint reachability, SigV4 credential resolution, protocol, and Transaction
   Search status (read-only).

## Consequences
Topology, RED metrics, evaluators and investigations remain Omni's job.
