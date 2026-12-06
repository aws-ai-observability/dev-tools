# Quickstart

Everything here runs on the captured fixtures in [`tests/fixtures`](../tests/fixtures/README.md):
no AWS account, no network, no model calls. Run the commands from the repository root after
installing the package:

```bash
cd packages/python && uv sync && cd ../..
alias agentic-observability-aws="packages/python/.venv/bin/agentic-observability-aws"
```

(Or `pip install agentic-observability-aws`. Sections 4b and 5b cover the v0.2 features; 5, 5a and 7
cover v0.3.)

## 1. Look at what Strands emits

```bash
agentic-observability-aws telemetry inspect tests/fixtures/strands/1.68.0/default/multi_agent_graph.json
```

A two-agent graph: `invoke_graph` at the root, one `invoke_agent` per node, model calls as `chat`.
Two things stand out: `system=strands-agents` names the framework, not the model provider, and
each `invoke_agent` repeats the `in=`/`out=` token counts of its `chat` spans.

## 2. Validate it

```bash
agentic-observability-aws telemetry validate tests/fixtures/strands/1.68.0/default/multi_agent_graph.json --profile omni --now 2026-11-28T10:00:00Z
```

`--profile omni` adds the CloudWatch OTLP endpoint limits and Omni's session rule. `--now` pins
the reference time for the endpoint's timestamp window (14 days back to 2 hours ahead), since the
fixtures were captured on 2026-11-28. Expect, among others:

| Finding | Why it matters |
|---|---|
| `SESSION-ROOT-MISSING`, `OMNI-ROOT-SESSION-MISSING` | Omni groups a session only by `session.id` on the root span; `invoke_graph` has none |
| `GENAI-USAGE-DOUBLE-COUNT` | Summing `gen_ai.usage.*` over all spans counts every token twice |
| `GENAI-PROVIDER-IS-FRAMEWORK` | `gen_ai.system=strands-agents` |
| `CONTENT-EVENT-PRESENT` | Prompts and completions are recorded in span events, with no opt-in |

`--mode strict` turns any warning or error into exit code 1, for CI:

```bash
agentic-observability-aws telemetry validate tests/fixtures/strands/1.68.0/default/multi_agent_graph.json --mode strict  # exits 1
```

## 3. Normalize, enrich and redact

```bash
agentic-observability-aws telemetry normalize tests/fixtures/strands/1.68.0/default/multi_agent_graph.json -o normalized.json --report changes.json
agentic-observability-aws telemetry validate normalized.json --profile omni --now 2026-11-28T10:00:00Z --mode strict
agentic-observability-aws telemetry inspect normalized.json
```

`normalize` applies the [`otel-genai@0.1.0`](../specifications/attribute-mappings/otel-genai@0.1.0.yaml)
rules, copies `session.id` onto the graph root, and redacts by default: content attributes and
events are removed, secrets are masked inside any remaining value, and stack-trace paths are cut
to the file name. The strict validation now passes. `changes.json` lists every change by rule, with
no content values. Use `--content mask` to keep events with masked values, or `--no-redact` to
reconcile names only.

Behavioural findings such as `TOOL-REPEATED-IDENTICAL-CALL` still work after redaction:
`normalize` keeps a SHA-256 prefix of each tool call's arguments
(`agentic_observability_aws.tool.call.fingerprint`), never the arguments themselves.

```bash
agentic-observability-aws telemetry normalize tests/fixtures/strands/1.68.0/default/tool_loop.json -o loop.json
agentic-observability-aws telemetry validate loop.json --min-severity warning
```

## 4. Do the same inside your application

<!-- quickstart:run -->
```python
import agentic_observability_aws as aoa

batch = aoa.load_otlp_json("tests/fixtures/strands/1.68.0/gen_ai_latest_experimental/tool_error.json")
aoa.Pipeline().process_batch(batch)
problems = [f for f in aoa.validate(batch) if f.severity is not aoa.Severity.INFO]
assert problems == [], problems
```

For live telemetry, call `configure()` once, **after** your telemetry setup (ADOT
auto-instrumentation in AgentCore Runtime, or `StrandsTelemetry().setup_otlp_exporter()`). It finds
the TracerProvider that is already installed and wraps its exporters, so every span is reconciled,
enriched and redacted before it leaves the process. It never installs a second provider
([ADR-0002](adr/0002-attach-to-existing-tracer-provider.md)).

```python
import agentic_observability_aws as aoa

result = aoa.configure()               # default redaction policy (ADR-0004)
print(result.wrapped, result.not_wrapped)
```

`result.not_wrapped` lists span processors with custom exporters. Wrap those exporters in
`aoa.ReconcilingSpanExporter` to process their spans too. Check it at start-up, or run `doctor`
inside the application:

```python
from agentic_observability_aws.diagnostics import doctor

for check in doctor.run():
    print(check.status, check.name, check.detail)
```

## 4b. Diagnose failures and estimate cost (v0.2)

```bash
agentic-observability-aws telemetry diagnose tests/fixtures/botocore/0.66b2/converse_throttled.json tests/fixtures/strands/1.68.0/default/tool_error.json tests/fixtures/strands/1.68.0/default/tool_loop.json
agentic-observability-aws telemetry diagnose tests/fixtures/botocore/0.66b2/converse_throttled.json --strict  # exits 1
```

Each failing trace gets one category from the
[failure taxonomy](../specifications/reliability-models/failure-taxonomy@1.yaml) (infrastructure,
model, agent, tool, memory, unknown), the span that failed first, the evidence and a confidence.
Here: the throttled `Converse` call is **infrastructure** (error class `throttling`), the failing
tool is **tool** (the agent recovered), and five identical tool calls are **agent**. Failed spans
also get an [error class](../specifications/reliability-models/error-classes@1.yaml)
(`agentic_observability_aws.error.class`), and the root span of a failing trace gets
`agentic_observability_aws.failure.category`, so you can filter on them in CloudWatch.

Bedrock model and guardrail spans get `agentic_observability_aws.cost.estimate_usd`, computed from a
[price table](../specifications/pricing/README.md) generated from the public AWS Price List. The
table's version is recorded next to every estimate:

<!-- quickstart:run -->
```python
import agentic_observability_aws as aoa

batch = aoa.load_otlp_json("tests/fixtures/botocore/0.66b2/converse_success.json")
(span,) = batch.spans()
span.attributes["gen_ai.request.model"] = "us.amazon.nova-pro-v1:0"  # a model in the price table
report = aoa.Report()
aoa.Pipeline().process_batch(batch, report)
# 42 input tokens at $0.80/M + 7 output tokens at $3.20/M, us-east-1 list price
assert span.attributes["agentic_observability_aws.cost.estimate_usd"] == 0.0000560
assert span.attributes["agentic_observability_aws.cost.price_table"] == "aws-bedrock@20261129014822"
```

Estimates use on-demand list prices. `diagnose` lists the price table used and a note for any
model priced outside it.

### Bedrock Guardrails and Knowledge Bases, in-process

`configure()` chains hooks onto botocore instrumentation (ADOT sets it up) so `ApplyGuardrail`,
`Retrieve` and `RetrieveAndGenerate` spans carry the guardrail ID, version, action and policy
units, and the knowledge-base ID, `top_k`, result count and top score. `Converse` spans get the
guardrail ID and version. Queries, passages and generated text stay out of the telemetry.

```python
import agentic_observability_aws as aoa

result = aoa.configure()
print(result.bedrock_hooks)  # installed | already_installed | botocore_not_instrumented | unavailable
```

## 5. Collector mode

The same mapping file generates OTTL for the Collector `transform` processor, and the default
redaction policy generates the Collector's content redaction. `collector config` puts both in
front of the backends you choose (v0.3):

```bash
agentic-observability-aws collector ottl
agentic-observability-aws collector config --backend cloudwatch --backend langfuse
agentic-observability-aws collector config --check collector/config/cloudwatch-otlp.yaml collector/config/multi-backend.yaml
```

Backends: `cloudwatch` (X-Ray and CloudWatch Logs OTLP endpoints with SigV4), `langfuse`,
`datadog`, `tempo` and `jaeger`. One traces pipeline fans out to all of them, after
`transform/genai`, `filter/content_events` and `transform/redact`. Ready-made configs are in
[`collector/config`](../collector/config); each lists the environment variables it reads.

The Collector applies the renames and removals, and removes content attributes and events.
Rolling up `invoke_agent` usage, deriving the provider from a child span, copying `session.id`
onto root spans, error classes, failure categories, tool-argument fingerprints, cost estimates,
pattern detectors and stack-trace trimming work across spans or values, and run in the SDK and CLI.

## 5a. Send fixtures to a Collector or backend (v0.3)

`telemetry send` posts OTLP/JSON over HTTP, normalized and redacted first unless `--raw` is given.
`--retime` moves the timestamps to now, for backends that search recent time windows. With the
local demo in [`examples/collector-routing`](../examples/collector-routing/README.md) running:

```bash
agentic-observability-aws telemetry send --retime tests/fixtures/strands/1.68.0/default/multi_agent_graph.json  # needs a Collector on localhost:4318
```

For services that export without a Collector, `cloudwatch_span_exporter()` sends straight to the
CloudWatch traces endpoint with SigV4 or an X-Ray API key
([`examples/cloudwatch`](../examples/cloudwatch/README.md)):

```python
import agentic_observability_aws as aoa
from agentic_observability_aws.integrations.cloudwatch import cloudwatch_span_exporter

aoa.configure(exporter=cloudwatch_span_exporter())  # pip install 'agentic-observability-aws[cloudwatch]'
```

## 5b. AgentCore (v0.2)

`telemetry validate` also checks traces whose resource marks them as AgentCore telemetry
(`cloud.platform=aws_bedrock_agentcore`, or an `/aws/bedrock-agentcore/...` log group): the
agent's spans must continue the `AgentCore.Runtime.Invoke` trace, and spans must carry
`session.id`. `doctor agentcore` checks the ADOT settings AgentCore Observability needs, from the
environment only:

```bash
agentic-observability-aws doctor agentcore
```

## 6. Per-span conformance with Weaver (optional)

```bash
pip install 'agentic-observability-aws[conformance]'
agentic-observability-aws telemetry validate tests/fixtures/strands/1.68.0/default/single_agent_tool.json --conformance --min-severity warning
```

This replays the spans into [OTel Weaver](https://github.com/open-telemetry/weaver) `live-check`
(a `weaver` binary on `PATH`, otherwise the `otel/weaver:v0.28.0` Docker image) against
semantic-conventions-genai v0.1.0, and merges its findings, marked `<weaver>`. On raw Strands output
Weaver reports `deprecated` for `gen_ai.system`, `gen_ai.usage.prompt_tokens` and
`gen_ai.usage.completion_tokens`. On normalized output it reports none.

## 7. TypeScript (v0.3)

The npm package runs the same mapping files in Node.js services
([README](../packages/typescript/README.md)):

```ts
import { configure } from "agentic-observability-aws";

configure(); // after NodeSDK.start(): reconcile, enrich and redact on the export path
```

Its tests reproduce the Python pipeline's output for every fixture
([`tests/golden`](../tests/golden/generate.py)).

## Finding reference

| Code | Severity | Check | Meaning |
|---|---|---|---|
| `GENAI-USAGE-DOUBLE-COUNT` | warning | cross-span | Span and one of its descendants both carry `gen_ai.usage.*` |
| `SESSION-ROOT-MISSING` | warning | cross-span | Descendants have `session.id`, the root does not |
| `GENAI-PROVIDER-IS-FRAMEWORK` | warning | cross-span | Provider attribute names the agent framework |
| `GENAI-MODEL-SPAN-NOT-CLIENT` | info | cross-span | Model-call span has kind INTERNAL |
| `TOOL-REPEATED-IDENTICAL-CALL` | warning | cross-span | Same tool and arguments ≥ 3 times in a trace (arguments hashed, never shown) |
| `TRACE-PARENT-MISSING` | warning | cross-span | Parent not in the batch while the trace has another root |
| `SPAN-ID-DUPLICATE`, `TRACE-ID-INVALID`, `SPAN-ID-INVALID`, `PARENT-SPAN-ID-INVALID` | error | cross-span | Broken identifiers |
| `TIMESTAMP-MISSING`, `TIMESTAMP-END-BEFORE-START` | error | cross-span | Broken timing |
| `CONTENT-ATTRIBUTE-PRESENT`, `CONTENT-EVENT-PRESENT` | warning | content | Prompts, completions or tool I/O are recorded |
| `SENSITIVE-VALUE-DETECTED` | error | content | A detector matched; the location and detector are shown, the value never is |
| `STACKTRACE-ABSOLUTE-PATH` | info | content | Stack trace contains absolute file paths |
| `OMNI-ROOT-SESSION-MISSING` | warning | omni | Root span without `session.id` is not grouped into an Omni session |
| `OMNI-SPAN-TOO-LARGE`, `OMNI-REQUEST-TOO-MANY-SPANS`, `OMNI-REQUEST-TOO-LARGE`, `OMNI-RESOURCE-SCOPE-TOO-LARGE` | error | omni | CloudWatch OTLP endpoint would reject the request |
| `OMNI-TIMESTAMP-OUT-OF-WINDOW` | error | omni | Outside 14 days past / 2 hours ahead |
| `OMNI-PROTOCOL-NOT-HTTP` | error | omni | `OTEL_EXPORTER_OTLP_(TRACES_)PROTOCOL=grpc`; the endpoints are HTTP only |
| `AGENTCORE-TRACE-NOT-CONTINUED` | error | agentcore | In AgentCore Runtime, an agent span starts a new trace instead of continuing `AgentCore.Runtime.Invoke` |
| `AGENTCORE-NOT-UNDER-INVOKE` | warning | agentcore | The invoke span is in the trace but the agent continued another context |
| `AGENTCORE-SESSION-ID-MISSING` | warning | agentcore | No agent span carries `session.id` |
| `AGENTCORE-SERVICE-NAME-MISSING` | warning | agentcore | Agent hosted outside AgentCore reports without `service.name` |
| `COST-NOT-ESTIMATED` | info | cost | Note naming the price table and the model or Region a Bedrock span used |
| `GENAI-PROVIDER-UNKNOWN` | warning | normalize | Framework-as-provider removed and the real provider could not be derived |
| `MAPPING-VERSION-UNVERIFIED` | info | normalize | Source version differs from the one the rules were verified against |
| Weaver advice ids (`deprecated`, `missing_attribute`, …) | by Weaver level | conformance | From `weaver registry live-check`; `not_stable` is filtered out |

Exit codes for `telemetry validate`: 0 report produced (always, in `--mode warn`), 1 findings at
warning or error in `--mode strict`, 2 unreadable input, bad options, or Weaver unavailable.
`telemetry diagnose`: 0, or 1 with `--strict` when a trace's outcome is `failed`; 2 for bad input.

## 8. Analyze completed agent behavior (v0.4)

```bash
$A telemetry analyze tests/fixtures/strands/1.68.0/default/tool_loop.json
$A telemetry analyze tests/fixtures/strands/1.68.0/default/tool_loop.json --format json
```

The captured loop produces loop/stagnation warnings without printing content. Add `--strict`
for a failing check, or `--annotated-output annotated.json` to write normalized/redacted spans
with root anomaly flags for downstream sampling. The same analysis is available in Python and
TypeScript. See [the behavioral guide](behavior.md) for thresholds, concurrency profiles,
reconstruction and `collector config --tail-sampling`.
