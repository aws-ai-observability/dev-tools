# agentic-observability-aws

> [`1.0.0` on PyPI](https://pypi.org/project/agentic-observability-aws/): `pip install agentic-observability-aws`.
> [TypeScript `1.0.0` release tarball](https://github.com/aws-ai-observability/dev-tools/releases/download/v1.0.0/agentic-observability-aws-1.0.0.tgz): `npm install https://github.com/aws-ai-observability/dev-tools/releases/download/v1.0.0/agentic-observability-aws-1.0.0.tgz`.
> Reconciliation, validation and redaction (v0.1); Bedrock Guardrail and Knowledge Base telemetry, cost estimates, error classes, failure taxonomy and AgentCore checks (v0.2); CloudWatch export, multi-backend Collector routing and the TypeScript SDK (v0.3); completed-trace behavioural analysis, concurrency profiling and AI-aware tail sampling (v0.4); offline chaos-experiment comparison and sampled recovery metrics (v0.5); outcome SLIs, Application Signals SLO generation and CI gates (v0.6).
> **v1.0:** stable SDK APIs, a pinned nonroot Collector image, security checks, measured benchmarks and production reference deployments. See the [production guide](docs/production.md), [API contract and migration](docs/api-stability.md), and [release procedure](docs/releasing.md).
> Start with the [quickstart](docs/quickstart.md), which runs entirely on captured fixtures. See the [ROADMAP](ROADMAP.md).

An open-source, AWS-first, OpenTelemetry-native toolkit for the telemetry of production AI and
agentic AI systems built on Amazon Bedrock, Amazon Bedrock AgentCore and the Strands Agents SDK,
and viewed in Amazon CloudWatch / CloudWatch Omni or any OTLP backend.

It **extends** the telemetry those services and frameworks already emit. It does not replace them:

- **Reconcile** Strands and botocore/Bedrock telemetry to OpenTelemetry
  [semantic-conventions-genai v0.1.0](specifications/semantic-conventions/README.md): deprecated names,
  framework-as-provider, double-counted token usage.
- **Validate** across spans: root `session.id` for CloudWatch Omni
  sessions, parent integrity, AWS OTLP endpoint limits, content exposure. Per-span conformance is delegated
  to [OTel Weaver](https://github.com/open-telemetry/weaver).
- **Redact** prompts, completions, tool arguments and secrets in attributes, span events and stack traces,
  failing closed.
- **Bedrock Guardrails and Knowledge Bases**: guardrail and knowledge-base telemetry for ApplyGuardrail,
  Retrieve and RetrieveAndGenerate, plus cost estimates for Bedrock calls.
- **Export and route**: send to CloudWatch in-process (SigV4 or X-Ray API key) or through generated
  Collector configs that fan out to CloudWatch, Langfuse, Datadog, Tempo and Jaeger, with content
  removed before every exporter.
- **Python and TypeScript**: both SDKs run the same versioned mapping files.
- **Behavioural observability**: completed-trace loop, retry, amplification, fan-out, stagnation,
  timeout and latency rules; concurrency-aware profiles and dependency reconstruction in both SDKs
  ([guide](docs/behavior.md)). Opt-in Collector tail sampling keeps anomalies and costly calls.
- **Chaos observability**: compare baseline/fault request latency and failure rates, correlate
  experiment metadata, and measure sampled recovery in both SDKs ([guide](docs/chaos.md)).
- **Operational reliability**: explicit task/tool outcomes, latency threshold counters, offline CI
  gates and generated Application Signals request-based SLO definitions ([guide](docs/reliability.md)).

It is deliberately **not** a backend, dashboard, agent framework or chaos platform.

## Why this scope

Spans captured from Strands 1.68.0 and botocore 0.66b2 ([fixtures](tests/fixtures/README.md)) show
that span generation is covered upstream, but the output is not ready to use as-is:
- names predate semconv-genai v0.1.0;
- the framework is reported as the model provider;
- agent spans repeat their children's token totals;
- Strands records content with no opt-in;
- graph root spans lack the `session.id` Omni groups on;
- Bedrock Guardrail and Knowledge Base calls carry no GenAI attributes.

Topology, evaluators, dashboards and SLO tracking already exist in CloudWatch Omni and Application
Signals, so the toolkit feeds them rather than replacing them. See the
[Phase 0 research report](docs/research/phase-0-report.md).

## Try it

```bash
cd packages/python && uv sync && cd ../..
A=packages/python/.venv/bin/agentic-observability-aws
$A telemetry validate tests/fixtures/strands/1.68.0/default/multi_agent_graph.json --profile omni --now 2026-11-28T10:00:00Z
$A telemetry normalize tests/fixtures/strands/1.68.0/default/multi_agent_graph.json -o normalized.json
$A telemetry diagnose tests/fixtures/botocore/0.66b2/converse_throttled.json tests/fixtures/strands/1.68.0/default/tool_error.json
```

In an application, after ADOT or Strands has set up telemetry:

```python
import agentic_observability_aws as aoa

aoa.configure()  # wraps the existing provider's exporters: reconcile, enrich, classify, redact
```

| Surface | What it does |
|---|---|
| `telemetry validate` | Cross-span, content-exposure, AgentCore and (`--profile omni`) CloudWatch OTLP / Omni checks; `--conformance` adds Weaver |
| `telemetry normalize` | Applies [`otel-genai@0.1.0`](specifications/attribute-mappings/otel-genai@0.1.0.yaml), enriches root `session.id`, adds error classes, failure categories and cost estimates, redacts |
| `telemetry analyze` | Completed-trace behavioral rules, dependency graph and concurrency profile; `--strict` and `--annotated-output` for sampling ([guide](docs/behavior.md)) |
| `telemetry compare` | Offline experiment correlation, baseline/fault degradation and sampled recovery; `--experiment`, `--strict` and redacted annotated OTLP ([guide](docs/chaos.md)) |
| `telemetry diagnose` | Failure category, root-cause span, evidence and confidence per failing trace ([taxonomy](specifications/reliability-models/failure-taxonomy@1.yaml)); Bedrock cost estimate per trace ([price tables](specifications/pricing/README.md)) |
| `reliability counters / gate / slo` | Explicit outcome SLI counters, offline CI gates and generated Application Signals request JSON ([guide](docs/reliability.md)) |
| `telemetry inspect` | Span tree with GenAI attributes and model-span token totals |
| `collector ottl` | Generates the Collector `transform` block from the same mapping file |
| `collector config` | Generates complete Collector configs for `cloudwatch`, `langfuse`, `datadog`, `tempo` and `jaeger`, with content redaction; `--tail-sampling` adds AI-aware sampling ([configs](collector/config), [routing example](examples/collector-routing/README.md)) |
| `telemetry send` | Replays OTLP/JSON files to a Collector or backend over OTLP/HTTP, normalized and redacted by default |
| `cloudwatch_span_exporter()` | OTLP/HTTP exporter for the CloudWatch traces endpoint, SigV4 or X-Ray API key ([example](examples/cloudwatch/README.md)) |
| `doctor`, `doctor omni`, `doctor agentcore` | Read-only checks: provider, Bedrock hooks, exporter endpoint and protocol, credentials, Transaction Search, AgentCore settings |
| `configure()` / `ReconcilingSpanExporter` | The same pipeline in-process, on the export path ([benchmark](benchmarks/README.md)), plus Guardrail / Knowledge Base attributes on botocore spans |
| TypeScript `configure()` / `reconcilingSpanProcessor()` | Reconciliation, session enrichment, fingerprints and redaction for OpenTelemetry JS ([README](packages/typescript/README.md)) |

## Repository layout

```text
packages/python/       Python SDK + CLI (agentic_observability_aws)
packages/typescript/   TypeScript SDK (npm: agentic-observability-aws)
collector/             Reference OpenTelemetry Collector configs and builder manifest
specifications/        Versioned convention mappings, schemas and reliability models (data, not code)
tests/                 Captured telemetry fixtures, golden outputs shared by both SDKs
examples/              Runnable examples (fixture-based first)
benchmarks/            Overhead benchmarks
docs/                  Research, ADRs, backlog, user docs
```

## Development

Requires Python ≥ 3.10 and [uv](https://docs.astral.sh/uv/). Node ≥ 20 is needed only for the TypeScript package.

```bash
cd packages/python
uv sync --extra dev --extra conformance
uv run pytest                          # unit + fixture tests, no network
AOA_INTEGRATION=1 uv run pytest        # also runs real Weaver and Collector in Docker
uv run ruff check . && uv run mypy src
uv run agentic-observability-aws --version
```

```bash
cd packages/typescript
npm ci
npm test                               # includes parity with the Python goldens
npm run build
```

## Design principles

1. Don't duplicate native AWS or OpenTelemetry functionality. Verify the need before building ([ADR-0001](docs/adr/0001-extend-not-replace.md)).
2. Never install a competing tracer provider ([ADR-0002](docs/adr/0002-attach-to-existing-tracer-provider.md)).
3. Mappings are versioned data backed by captured fixtures ([ADR-0003](docs/adr/0003-versioned-convention-mappings.md)).
4. Redaction covers attributes, events and stack traces, and fails closed ([ADR-0004](docs/adr/0004-privacy-fail-closed.md)).
5. Feed native AWS services (Omni, Application Signals SLOs) rather than rebuilding them ([ADR-0005](docs/adr/0005-omni-via-cloudwatch-otlp.md), [ADR-0006](docs/adr/0006-slos-via-application-signals.md)).
6. Route through generated Collector configs, and keep both SDKs on the same mapping files ([ADR-0008](docs/adr/0008-collector-routing-and-shared-mappings.md)).
7. No AWS resources, costs or package publishing without explicit approval.
8. No claims of novelty or performance without evidence.

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
