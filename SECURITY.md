# Security Policy

## Supported versions
Security fixes go to the latest 1.x minor release. Upgrade to the latest patch release;
0.x releases receive no further fixes after 1.0.

## Reporting a vulnerability
Do not open a public issue. Use GitHub's private vulnerability reporting
("Security" → "Report a vulnerability") on this repository. Expect
acknowledgement within 5 business days.

## Scope of particular concern
- Sensitive content (prompts, completions, tool arguments, credentials) leaking past redaction to an exporter.
- Diagnostics (`doctor`) output exposing secrets.
- Any code path that modifies AWS resources or IAM. The toolkit is read-only by design.

## Trust boundaries

The SDK/CLI default policy removes named content attributes/events and scans remaining span,
event and link attribute values and status text for known secret/PII patterns. It is not a
universal PII detector. Span names, attribute keys, resource/scope metadata, baggage and arbitrary
logs must be content-free at their source. Binary attributes and unknown secret formats are not
pattern-scanned. `keep`, disabled redaction and raw replay are explicit bypasses.

On a detector error both SDKs clear all span attributes/events, link attributes and status text.
The exporter drops a batch if conversion or processing throws. Diagnostic exception payloads are
suppressed; do not attach raw exceptions to external error handlers. Collector redaction is
name-based only and errors propagate to drop affected data. Its logs pipeline is pass-through
and needs a separate policy before handling sensitive logs.

The SDK is an in-process library, not a sandbox for malicious input. Bound request size, span
count, nesting, attribute lengths and concurrent traces before offline ingestion; use isolated
workers for untrusted files. `max_traces` bounds trace count, not every attribute or per-trace
state size. Custom detectors are trusted code and must avoid pathological regexes.

Private OTLP receivers require network isolation and transport authentication. Do not expose
reference receivers directly to the internet. Use workload identity for backend credentials,
keep configuration and telemetry artifacts private, and deploy images by digest. See
[production operations](docs/production.md) for deployment and rollout guidance.

## Automated checks

CI audits the locked Python runtime/export/test dependencies and npm dependencies, runs CodeQL
for both languages, and scans the built Collector image for fixable high/critical vulnerabilities.
Dependabot proposes dependency and base-image updates weekly. Audits use advisory services;
telemetry fixtures and workload credentials are never sent to them. A clean scan is evidence
about known advisories at scan time, not a guarantee of absence of vulnerabilities.
