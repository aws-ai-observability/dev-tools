# ADR-0006: Agent SLOs run on CloudWatch Application Signals

Status: Accepted. Date: 2026-11-27.

## Context
`CreateServiceLevelObjective` supports SLOs on any CloudWatch metric or metric-math expression.
Request-based SLOs measure good/total requests, and each SLO supports up to 10 burn-rate
configurations and error-budget reports.

## Decision
- The reliability module **emits counters** (for example `agent.task.total` and `agent.task.good`,
  `agent.tool.total` and `agent.tool.good`) from completed traces or explicit outcome signals. They are
  emitted with low-cardinality dimensions only (service, agent name, environment).
- The `reliability:` YAML config compiles to `CreateServiceLevelObjective` request bodies
  (`RequestBasedSliConfig` + `Goal` + `BurnRateConfigurations`). The CLI prints or writes them;
  applying them is a separate explicit user action.
- Compliance, burn rate and error budget come from Application Signals. A local evaluator over fixture
  data exists only for CI gates and non-AWS backends.
- Task success comes from explicit application outcome attributes or evaluator results, never from
  span status alone.

## Consequences
No parallel SLO store. Counters are computed before sampling, so SLIs are not biased by trace sampling.
