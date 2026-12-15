# ADR-0012: Stable 1.x surface and a reproducible Collector distribution

Status: Accepted (2026-12-14)

## Context

The 0.6 toolkit already has fixture-backed SDKs and real upstream Collector/Weaver integration
coverage. A stable release additionally needs a supported API boundary, installed-artifact tests,
repeatable container builds, vulnerability checks and operational guidance. Export-path failures
must not leak exception payloads or partially scanned telemetry.

## Decision

Stabilize package-root APIs with reviewed export/parameter snapshots and documented SemVer rules.
Keep schema/mapping versions independent. Preserve the current feature difference between Python
and TypeScript explicitly; completed-execution assembly and metric export remain caller-owned.

Build the existing upstream-component OCB manifest inside a pinned Go image, then copy only the
binary and default config into a pinned distroless nonroot runtime. CI tests this exact distribution
against all configs and a real Jaeger backend, scans it, and publishes tagged amd64 images with
SBOM/provenance. Multi-architecture publication can follow separately after native validation.

Fail redaction processor errors closed. Remove exception payloads from internal diagnostics;
clear every unscanned span/event/link/status payload on detector failure. Keep metadata trust
boundaries and bypasses explicit. Add scheduled dependency audits, CodeQL and Dependabot.

## Consequences

Production readiness is an artifact/contract/operability commitment, not a claim of live AWS
validation, universal secret detection, crash durability, full SDK feature parity or a measured
application-latency target. Publish reproducible microbenchmark evidence and require workload
canaries for those deployment-specific claims. See `docs/production.md` and `docs/api-stability.md`.
