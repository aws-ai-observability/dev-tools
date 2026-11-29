"""``SpanExporter`` wrapper that reconciles, enriches and redacts spans before export (V-09).

ADR-0002: the SDK calls span processors in registration order and ``ReadableSpan`` is immutable
after ``on_end``, so the toolkit cannot rely on running first. It wraps the exporters instead:
every span is processed on the export path, after it ended and before any byte leaves.

Processing runs on the exporter's thread (the ``BatchSpanProcessor`` worker), not on the thread
that ended the span. Cross-span rules keep per-trace state between batches.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Sequence

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

from agentic_observability_aws.core.model import end_order
from agentic_observability_aws.core.sdk_bridge import from_readable, to_readable
from agentic_observability_aws.processors.pipeline import Pipeline, PipelineConfig

logger = logging.getLogger(__name__)


class ReconcilingSpanExporter(SpanExporter):
    def __init__(self, exporter: SpanExporter, config: PipelineConfig | None = None) -> None:
        self.exporter = exporter
        self.pipeline = Pipeline(config)
        self._lock = threading.Lock()
        self.batch_failures = 0

    def _transform(self, spans: Sequence[ReadableSpan]) -> list[ReadableSpan]:
        resources: dict[int, object] = {}
        scopes: dict[int, object] = {}
        models = [
            (from_readable(s, resources, scopes), s)  # type: ignore[arg-type]
            for s in spans
        ]
        originals = {id(m): s for m, s in models}
        ordered = end_order([m for m, _ in models])
        with self._lock:
            for m in ordered:
                self.pipeline.process_span(m)
        return [to_readable(m, originals[id(m)]) for m, _ in models]

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        try:
            out = self._transform(spans)
        except Exception:
            # Fail closed: an unprocessed batch may contain unredacted content (ADR-0004).
            self.batch_failures += 1
            logger.exception("agentic-observability-aws: dropped a batch of %d spans", len(spans))
            return SpanExportResult.FAILURE
        return self.exporter.export(out)

    def shutdown(self) -> None:
        self.exporter.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self.exporter.force_flush(timeout_millis)
