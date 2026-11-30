# Contributing

Start with [ROADMAP.md](ROADMAP.md), [docs/backlog.md](docs/backlog.md) and the
[Phase 0 research report](docs/research/phase-0-report.md).

## Ground rules

- **Evidence before code.** A new mapping, instrumentation or rule must cite official docs, upstream
  source, or a captured fixture in `tests/fixtures/`. Never invent AWS APIs or telemetry attributes.
- **Tests with every change**: unit tests, plus fixture-based contract tests for anything touching
  telemetry shape.
- **No live AWS in routine CI.** Use fixtures and mocks. Live tests are opt-in, budgeted, and use
  temporary credentials.
- **Privacy:** fixtures must not contain real prompts, completions, credentials, account IDs or local
  file paths. Use synthetic data and the capture scripts in `tests/fixtures/capture/`.
- Significant design choices get an ADR in `docs/adr/`.

## Workflow

```bash
cd packages/python
uv sync --extra dev --extra conformance
uv run ruff format . && uv run ruff check . && uv run mypy src && uv run pytest
AOA_INTEGRATION=1 uv run pytest -m integration   # real Weaver + Collector in Docker
```

Changing a mapping file? Regenerate the Collector config
(`uv run agentic-observability-aws collector ottl --write ../../collector/config/cloudwatch-otlp.yaml`)
and, if the loader models changed, `specifications/telemetry-schemas/attribute-mapping.schema.json`.

Refreshing Bedrock prices? Run `uv run python ../../specifications/pricing/generate_aws_bedrock.py`
(public AWS Price List, no credentials). It writes a new `aws-bedrock@<version>.yaml`; point
`DEFAULT_PRICE_TABLE` in `core/specs.py` at it and keep older tables so existing estimates stay
traceable.

Use [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, …) and
update `CHANGELOG.md` under *Unreleased*.

## Changing a mapping, the redaction policy or a Collector backend

Mapping files and the default redaction policy drive the Python SDK, the TypeScript SDK and the
Collector configs. After changing one, regenerate and commit the outputs, then run both test
suites:

```bash
packages/python/.venv/bin/python tests/golden/generate.py           # goldens the TypeScript tests reproduce
A=packages/python/.venv/bin/agentic-observability-aws
for f in collector/config/*.yaml examples/collector-routing/tempo-jaeger.yaml; do
  $A collector config --write "$f" $(sed -n 's/^# generated-with: //p' "$f")
done
(cd packages/python && uv run pytest) && (cd packages/typescript && npm test)
```

CI fails when the goldens or any generated config are out of date. `AOA_INTEGRATION=1` also runs
every reference config through the Collector-contrib binary and checks Collector redaction against
the SDK redactor.
