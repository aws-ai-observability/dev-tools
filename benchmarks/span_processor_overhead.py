"""Backlog V-15: per-span cost of ReconcilingSpanExporter.

The wrapper runs on the export path (the BatchSpanProcessor worker thread), not on the thread
that ends the span. This measures the extra export-path time per span: wrapper + in-memory
exporter versus the in-memory exporter alone, over the captured Strands and botocore fixtures.

    cd packages/python
    uv run python ../../benchmarks/span_processor_overhead.py [--rounds 200]
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import time
from importlib.metadata import version
from pathlib import Path
from typing import Any

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agentic_observability_aws.core import otlp_json
from agentic_observability_aws.core.model import end_order
from agentic_observability_aws.core.sdk_bridge import to_readable
from agentic_observability_aws.exporters.reconciling import ReconcilingSpanExporter
from agentic_observability_aws.processors.pipeline import PipelineConfig

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def fixture_spans() -> list[ReadableSpan]:
    out: list[ReadableSpan] = []
    for path in sorted(FIXTURES.rglob("*.json")):
        batch = otlp_json.load(path)
        r: dict[int, Any] = {}
        s: dict[int, Any] = {}
        out += [to_readable(x, None, r, s) for x in end_order(list(batch.spans()))]
    return out


def per_span_ns(spans: list[ReadableSpan], config: PipelineConfig | None, rounds: int) -> list[float]:
    """Export one span per call (SimpleSpanProcessor-style, the worst case) and time each call."""
    samples: list[float] = []
    for _ in range(rounds):
        memory = InMemorySpanExporter()
        exporter: Any = memory if config is None else ReconcilingSpanExporter(memory, config)
        for span in spans:
            t0 = time.perf_counter_ns()
            exporter.export((span,))
            samples.append(time.perf_counter_ns() - t0)
    return samples


def batch_ns(spans: list[ReadableSpan], config: PipelineConfig | None, rounds: int) -> float:
    """Average per-span time when the whole fixture set is exported as one batch."""
    total = 0
    for _ in range(rounds):
        memory = InMemorySpanExporter()
        exporter: Any = memory if config is None else ReconcilingSpanExporter(memory, config)
        t0 = time.perf_counter_ns()
        exporter.export(tuple(spans))
        total += time.perf_counter_ns() - t0
    return total / (rounds * len(spans))


def pct(xs: list[float], p: float) -> float:
    return statistics.quantiles(xs, n=100)[int(p) - 1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=200)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.rounds < 2:
        ap.error("--rounds must be at least 2")

    spans = fixture_spans()
    configs: dict[str, PipelineConfig | None] = {
        "baseline (in-memory exporter)": None,
        "normalize only": PipelineConfig(
            enrich_session=False,
            classify_errors=False,
            failure_taxonomy=False,
            fingerprint_tools=False,
            cost=False,
            redaction=None,
        ),
        "v0.1 default (normalize + enrich + redact)": PipelineConfig(
            classify_errors=False, failure_taxonomy=False, fingerprint_tools=False, cost=False
        ),
        "v0.2 default (+ classify, fingerprint, cost)": PipelineConfig(),
    }
    per_span_ns(spans, PipelineConfig(), 20)  # warm-up: caches, regexes, imports

    rows = []
    for label, cfg in configs.items():
        single = per_span_ns(spans, cfg, args.rounds)
        rows.append(
            {
                "config": label,
                "p50_us": pct(single, 50) / 1000,
                "p95_us": pct(single, 95) / 1000,
                "p99_us": pct(single, 99) / 1000,
                "batch_mean_us": batch_ns(spans, cfg, args.rounds) / 1000,
            }
        )
    base = rows[0]
    for r in rows[1:]:
        r["added_p95_us"] = r["p95_us"] - base["p95_us"]
        r["added_batch_mean_us"] = r["batch_mean_us"] - base["batch_mean_us"]

    conditions = {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "machine": platform.machine(),
        "processor": platform.processor() or platform.machine(),
        "cpus": os.cpu_count(),
        "opentelemetry-sdk": version("opentelemetry-sdk"),
        "agentic-observability-aws": version("agentic-observability-aws"),
        "spans_per_round": len(spans),
        "rounds": args.rounds,
    }
    if args.json:
        print(json.dumps({"conditions": conditions, "results": rows}, indent=2))
        return
    print(json.dumps(conditions))
    print(f"{'config':40} {'p50 µs':>8} {'p95 µs':>8} {'p99 µs':>8} {'batch µs':>9} {'+p95 µs':>8}")
    for r in rows:
        added = f"{r['added_p95_us']:8.1f}" if "added_p95_us" in r else f"{'':>8}"
        print(
            f"{r['config']:40} {r['p50_us']:8.1f} {r['p95_us']:8.1f} {r['p99_us']:8.1f} "
            f"{r['batch_mean_us']:9.1f} {added}"
        )


if __name__ == "__main__":
    main()
