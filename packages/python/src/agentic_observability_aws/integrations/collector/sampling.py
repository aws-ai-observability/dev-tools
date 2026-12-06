"""AI-aware policies for Collector-contrib 0.166.0's upstream tail sampling processor.

See its version-pinned README (linked from docs/behavior.md). These policies consume metadata;
they cannot reconstruct loops. All spans of a trace must reach the same Collector instance.
"""

from __future__ import annotations

from typing import Any

from agentic_observability_aws.observability.behavior import BEHAVIOR_FLAG


def processor() -> dict[str, Any]:
    """OR policies: errors, slow traces, explicit anomalies, estimated cost, 10% baseline.

    Costs are per span, not trace sums. A five-cent span is retained. Decision wait must be
    tuned above trace completion time; memory and caches bound retained trace state, not bytes.
    """
    return {
        "tail_sampling/ai": {
            "decision_wait": "60s",
            "num_traces": 50_000,
            "expected_new_traces_per_sec": 100,
            "decision_cache": {"sampled_cache_size": 100_000, "non_sampled_cache_size": 100_000},
            "policies": [
                {
                    "name": "errors",
                    "type": "status_code",
                    "status_code": {"status_codes": ["ERROR"]},
                },
                {"name": "slow", "type": "latency", "latency": {"threshold_ms": 30_000}},
                {
                    "name": "behavior",
                    "type": "boolean_attribute",
                    "boolean_attribute": {"key": BEHAVIOR_FLAG, "value": True},
                },
                {
                    "name": "costly-model-call",
                    "type": "ottl_condition",
                    "ottl_condition": {
                        "error_mode": "ignore",
                        "span": [
                            'span.attributes["agentic_observability_aws.cost.estimate_usd"] >= 0.05'
                        ],
                    },
                },
                {
                    "name": "baseline",
                    "type": "probabilistic",
                    "probabilistic": {"sampling_percentage": 10},
                },
            ],
        }
    }
