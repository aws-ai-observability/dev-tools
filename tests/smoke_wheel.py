"""Executed by an isolated interpreter with only the built wheel installed."""

import agentic_observability_aws as aoa
from agentic_observability_aws.core.specs import specifications_dir

assert "site-packages" in str(specifications_dir())
assert aoa.Pipeline().mapping is not None
batch = aoa.load_otlp_json  # public import is present
assert aoa.RedactionPolicy().content == "remove"
config = aoa.ReliabilityConfig(
    name="wheel-smoke",
    sli="agent.task.success_rate",
    service_name="smoke",
    agent_name="smoke",
    environment="test",
)
assert aoa.application_signals_slo(config)["RequestBasedSliConfig"]
print("wheel and bundled specifications: ok")
