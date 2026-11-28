# Benchmarks

Results are only reported with the conditions they were measured under.

## V-15: `ReconcilingSpanExporter` overhead

[`span_processor_overhead.py`](span_processor_overhead.py) measures the export-path time the
toolkit adds per span. It exports the 80 spans from `tests/fixtures/` one span per call (the
`SimpleSpanProcessor` pattern and the worst case), and then as one batch. Each export goes through
the wrapper into an in-memory exporter, and is compared with the in-memory exporter alone.

```bash
cd packages/python
uv run python ../../benchmarks/span_processor_overhead.py --rounds 300
```

### Where the cost lands

The wrapper runs inside `SpanExporter.export()`. With `BatchSpanProcessor`, the default in ADOT
and Strands, that is the processor's background worker thread. The thread that ends the span
(your agent code) pays nothing extra. With `SimpleSpanProcessor`, export runs inline, so the
numbers below add directly to `span.end()`.

### Results (2026-11-28)

| Configuration | p50 µs | p95 µs | p99 µs | batch mean µs/span | added p95 µs |
|---|---:|---:|---:|---:|---:|
| baseline (in-memory exporter) | 0.2 | 0.2 | 0.2 | 0.0 | — |
| normalize only | 15.7 | 22.1 | 28.7 | 14.1 | **21.9** |
| normalize + enrich + redact (default) | 33.4 | 60.9 | 127.5 | 36.8 | **60.7** |

Conditions: AMD Ryzen 5 7640HS (12 logical CPUs), Linux x86_64, CPython 3.14.7,
opentelemetry-sdk 1.45.2, agentic-observability-aws 0.1.0, 300 rounds × 80 spans after a
20-round warm-up, single process, no other load.

Reading: a 10-span Strands turn costs about 0.4–0.6 ms of export-thread CPU with the default
policy. About a third of it is conversion between SDK spans and the internal model. Most of the
rest is running the seven pattern detectors over every string value; the p99 tail comes from
spans with long event payloads. Fewer detectors (`RedactionPolicy(detectors=(...))`) reduce it.
