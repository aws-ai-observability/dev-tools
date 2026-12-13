# Offline reliability example

From the repository root:

```bash
A=packages/python/.venv/bin/agentic-observability-aws
$A reliability counters examples/reliability/requests.json --config examples/reliability/task-success.yaml
$A reliability gate examples/reliability/requests.json --config examples/reliability/task-success.yaml
$A reliability slo --config examples/reliability/task-success.yaml
```

The synthetic OTLP contains three explicit successful tasks and excluded child spans. It uses no
AWS clients or credentials. Change one root's boolean `aoa.task.success` to false to fail the gate;
remove it to get insufficient evidence. See the [guide](../../docs/reliability.md) for SDK emission,
unknown handling, metric export and SLO application requirements.
