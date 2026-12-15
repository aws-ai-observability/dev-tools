# API stability and upgrading to 1.0

The supported Python API is the names in `agentic_observability_aws.__all__`.
The TypeScript API is the package-root exports in `src/index.ts`, including exported types.
Use package-root imports in applications. Python submodules, private SDK attributes and generated
Collector implementation details are internal and may change in a minor release.

Within 1.x, existing supported calls and documented report fields keep their meaning. Additive
options, exports, optional report fields and new findings may arrive in minor releases. Consumers
must tolerate unknown report fields, findings and attribute names. Breaking removals, required
parameters or incompatible meaning changes require a major release. Security fixes may remove
unsafe output immediately; they are recorded in the changelog.

`tests/api/` records Python parameter names, calling conventions and requiredness, and TypeScript
runtime/type export names. Both suites check these snapshots. Snapshot changes require API review;
they are guards, not a substitute for reviewing types, defaults and behavior. Existing fixture,
golden and SDK integration tests protect behavior. Mapping profiles, reliability schemas and chaos
schemas keep their independent version identifiers. Package 1.0 does not rename them.

## Migration from 0.6

Existing supported calls continue to work. Upgrade the Python package and TypeScript package
together when sharing golden reports. Review these deliberate hardening changes:

- `max_traces` / `maxTraces` must be positive integers (safe integers in JavaScript).
- A detector failure clears **all** span attributes, event payloads, link attributes and status
  text. The span identity/timing remains; the redactor failure count increases.
- Internal Python exception diagnostics and TypeScript exporter failure callbacks carry fixed
  messages rather than exception payloads, which may include private telemetry.
- Regenerate Collector configs to use `error_mode: propagate` on redaction processors. A privacy
  processor error drops the affected data rather than exporting partially processed content.

## Supported combinations

Python requires 3.10 or newer; CI covers 3.10, 3.12 and 3.13 with the locked dependencies.
Node requires 20 or newer and OpenTelemetry JS trace SDK 2.x; CI covers Node 20, 22 and 24.
Python's OTel dependency minimum remains 1.30. The private provider/exporter layout used by
`configure()` may change upstream: check `not_wrapped` / `notWrapped` at startup and fail your
startup check if any intended destination is unprotected. Prefer explicitly constructing
`ReconcilingSpanExporter` (Python) or `reconcilingSpanProcessor` (TypeScript) where possible.
Call configuration before emitting telemetry; flush and shut down the provider on termination.

Both SDKs provide reconciliation, session enrichment, fingerprints, redaction, completed-trace
behavior/chaos analysis and reliability counters/gates/SLO requests. Python additionally provides
the CLI, validator, Bedrock hooks, error/failure enrichment, cost estimates and CloudWatch exporter.
TypeScript does not add those Python-only attributes. Completed-trace APIs require caller-owned
complete unsampled traces and once-only delivery. Streaming reconciliation batches are not
completed executions and must not be used as reliability denominators.
