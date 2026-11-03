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
uv sync --extra dev
uv run ruff format . && uv run ruff check . && uv run mypy src && uv run pytest
```

Use [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, …) and
update `CHANGELOG.md` under *Unreleased*.
