# agentic-observability-aws (TypeScript)

OpenTelemetry JS SDK for agent telemetry on AWS. It reconciles spans from the Strands Agents SDK and
botocore-style Bedrock instrumentation to OpenTelemetry
[semantic-conventions-genai v0.1.0](https://github.com/aws-ai-observability/dev-tools/blob/main/specifications/semantic-conventions/README.md),
copies `session.id` onto root spans for CloudWatch Omni sessions, fingerprints tool arguments, and
redacts prompts, completions, tool payloads and secrets before export, failing closed.

It is driven by the same versioned mapping files as the
[Python SDK](https://pypi.org/project/agentic-observability-aws/), shipped inside the package, and
is tested against golden outputs of the Python pipeline on every captured fixture.

```bash
npm install agentic-observability-aws @opentelemetry/api @opentelemetry/sdk-trace-base
```

## Wrap the exporters of the provider you already have

Call `configure()` once, after the SDK is started (`NodeSDK.start()`, ADOT). It finds the
installed provider and wraps the exporters of its `BatchSpanProcessor` and `SimpleSpanProcessor`
instances, so every span is processed on the export path. It never installs a second provider.

```ts
import { configure } from "agentic-observability-aws";

const result = configure(); // default redaction policy: content removed
console.log(result.wrapped, result.notWrapped);
```

## Or build the provider with a reconciling processor

```ts
import { NodeTracerProvider } from "@opentelemetry/sdk-trace-node";
import { OTLPTraceExporter } from "@opentelemetry/exporter-trace-otlp-proto";
import { reconcilingSpanProcessor } from "agentic-observability-aws";

const provider = new NodeTracerProvider({
  spanProcessors: [reconcilingSpanProcessor(new OTLPTraceExporter({ url: "http://localhost:4318/v1/traces" }))],
});
provider.register();
```

Send to a Collector generated with `agentic-observability-aws collector config` to route the
spans to CloudWatch, Langfuse, Datadog, Tempo or Jaeger.

## Offline

```ts
import { readFileSync } from "node:fs";
import { otlpJson, Pipeline, Report } from "agentic-observability-aws";

const batch = otlpJson.parse(readFileSync("traces.json", "utf8"));
const report = new Report();
new Pipeline().processBatch(batch, report);
console.log(report.changes.length, "changes");
```

## Options

| `PipelineConfig` | Default | |
|---|---|---|
| `mapping` | `"otel-genai@0.1.0"` | Profile name, YAML path, or a loaded `MappingFile` |
| `normalize` | `true` | Apply the mapping rules |
| `enrichSession` | `true` | Copy `session.id` onto root spans that lack it |
| `fingerprintTools` | `true` | Keep `agentic_observability_aws.tool.call.fingerprint` through redaction |
| `redaction` | default policy | `{ content: "remove" \| "mask" \| "keep", detectors, customPatterns, … }`, or `null` to disable |

Error classes, failure categories and Bedrock cost estimates are computed by the Python CLI, which
reads the output of this SDK: `agentic-observability-aws telemetry diagnose traces.json`.

`AGENTIC_OBSERVABILITY_AWS_SPECIFICATIONS` points the SDK at another `specifications/` directory.
Requires Node.js 20 or later. License: MIT.

## Behavioral observability (0.4)

Analyze completed traces, reconstruct dependencies and profile overlapping work with the
[behavioral guide](../../docs/behavior.md). Analysis does not mutate input or buffer streaming
export batches. Rules report evidence without names, payloads or exception messages.

```typescript
import { analyzeBehavior, annotateBehavior, profileTrace, reconstructTrace } from "agentic-observability-aws";
// batch is a completed OTLP/JSON TraceBatch, loaded with otlpJson.parse().
const report = analyzeBehavior(batch, { repeat_threshold: 3 });
// Explicit opt-in after trace assembly, before the existing redaction/export path:
annotateBehavior(batch);
```

## Chaos observability (0.5)

TypeScript `parseExperiment()`, `compareExperiment()` and `annotateExperiment()`
correlate complete request traces with explicit experiment windows, compare baseline/fault latency
and failure rates, and report sampled recovery. Run the [offline example](../../examples/chaos/README.md)
and see the [chaos guide](../../docs/chaos.md) for schemas, thresholds and measurement limits.

See the [v0.6 reliability guide](../../docs/reliability.md) for outcome SLI counters,
Application Signals SLO request generation, OTel metric emission and offline CI gates.

## Stable 1.x contract

Read the [API/migration guide](https://github.com/aws-ai-observability/dev-tools/blob/main/docs/api-stability.md)
and [production operations](https://github.com/aws-ai-observability/dev-tools/blob/main/docs/production.md).
The TypeScript SDK performs synchronous transformation on Node's event loop. Use the batch
processor, flush/shut down on termination, and measure application latency under representative
load. Python-only cost/error/Bedrock enrichment is not added by this SDK. Detector failures clear
all span attributes, events, link attributes and status text; resource/scope metadata and names
must be content-free at their source.
