# Architecture Decision Records

Format: context, decision, consequences.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-extend-not-replace.md) | Extend native AWS/OTel telemetry; do not re-instrument | Accepted |
| [0002](0002-attach-to-existing-tracer-provider.md) | Attach to the existing TracerProvider; never install a competing one | Accepted |
| [0003](0003-versioned-convention-mappings.md) | Declarative, versioned convention mappings targeting semconv-genai v0.1.0 | Accepted |
| [0004](0004-privacy-fail-closed.md) | Redaction covers attributes, events and stack traces, and fails closed | Accepted |
| [0005](0005-omni-via-cloudwatch-otlp.md) | Reach CloudWatch Omni via standard CloudWatch OTLP endpoints | Accepted |
| [0006](0006-slos-via-application-signals.md) | Agent SLOs run on CloudWatch Application Signals | Accepted |
| [0007](0007-weaver-for-per-span-conformance.md) | Per-span conformance via OTel Weaver; toolkit owns cross-span rules | Accepted |
| [0008](0008-collector-routing-and-shared-mappings.md) | Route to backends through generated Collector configs; share mappings across SDKs | Accepted |
| [0009](0009-completed-trace-behavior.md) | Completed-trace behavioral analysis and upstream tail sampling | Accepted |
| [0010](0010-offline-chaos-comparison.md) | Offline chaos correlation, degradation comparison and sampled recovery | Accepted |
| [0011](0011-explicit-outcome-reliability.md) | Explicit outcome SLIs, scoped counters and offline CI reliability gates | Accepted |
| [0012](0012-stable-production-release.md) | Stable 1.x APIs, reproducible Collector image and production contracts | Accepted |
