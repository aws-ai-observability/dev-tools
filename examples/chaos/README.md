# Offline chaos comparison

This example uses synthetic OTLP request/tool spans and a mock timeout. It does not invoke models,
AWS, Chaos Toolkit or a fault executor. The input contains a synthetic content field to demonstrate
that reports omit payloads and annotated export removes content.

From the repository root, after syncing the Python package:

```bash
A=packages/python/.venv/bin/agentic-observability-aws
$A telemetry compare examples/chaos/mock-traces.json --experiment examples/chaos/experiment.json
$A telemetry compare examples/chaos/mock-traces.json --experiment examples/chaos/experiment.json \
  --format json --annotated-output annotated.json
```

Expected: 3 requests per phase, 400% p95 latency increase, 100 percentage-point failure-rate
increase, degradation true, recovery observed after 100 ms with 3 stable samples. `--strict`
returns 1 because a recovered fault still caused degradation. Normal report mode returns 0.

Fixtures can be reproduced with `packages/python/.venv/bin/python tests/chaos/generate.py` from
the repository root. The generator also writes the nine parity test cases; regenerate report
goldens with `packages/python/.venv/bin/python tests/golden/resilience.py` from the repository root.
See [the chaos guide](../../docs/chaos.md) for SDK usage and real-tool metadata adaptation.
