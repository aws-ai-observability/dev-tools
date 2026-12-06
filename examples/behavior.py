"""Run from the repository root after installing packages/python; no network or AWS."""
from pathlib import Path

from agentic_observability_aws import analyze_behavior, load_otlp_json

fixture = Path(__file__).resolve().parents[1] / "tests/fixtures/strands/1.68.0/default/tool_loop.json"
for trace in analyze_behavior(load_otlp_json(fixture))["traces"]:
    print(f"trace {trace['trace_id']}: peak concurrency {trace['profile']['peak_concurrency']}")
    for finding in trace["findings"]:
        print(f"  {finding['code']}: {finding['context']}")
