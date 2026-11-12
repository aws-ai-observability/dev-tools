# ADR-0002: Attach to the existing TracerProvider

Status: Accepted. Date: 2026-11-27.

## Context
In AgentCore Runtime, ADOT configures OTel through injected env vars. Strands has its own telemetry
setup helper. Installing a second global `TracerProvider` silently drops spans or duplicates export.

## Decision
`configure()` detects an already-installed SDK `TracerProvider` and adds the toolkit's
`SpanProcessor`s to it. It creates a provider only when none exists **and** the user explicitly asks
for export configuration. `agentic-observability-aws doctor` reports which provider is active and who installed it.

## Consequences
- Processing order matters. Redaction must run before any exporting processor. Because the SDK
  calls processors in registration order, the toolkit wraps exporters (or documents Collector mode)
  rather than relying on being first.
- Some processing (tail sampling, cross-span checks) cannot happen in-process and belongs in Collector mode.
