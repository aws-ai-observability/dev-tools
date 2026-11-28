"""normalize → enrich → redact, for one span at a time or for a whole batch.

The in-process exporter wrapper feeds spans as they are exported. The CLI replays each trace of a
batch in end order through a fresh state, so both see the same results (ADR-0003).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from agentic_observability_aws.core.model import Span, TraceBatch, end_order
from agentic_observability_aws.core.specs import DEFAULT_MAPPING
from agentic_observability_aws.processors.enricher import session
from agentic_observability_aws.processors.normalizer.engine import (
    Report,
    RuleEngine,
    TraceState,
    TraceStateStore,
)
from agentic_observability_aws.processors.normalizer.mapping import MappingFile, load_mapping
from agentic_observability_aws.processors.redactor.redactor import (
    DEFAULT_POLICY,
    RedactionPolicy,
    Redactor,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PipelineConfig:
    mapping: str | MappingFile = DEFAULT_MAPPING
    normalize: bool = True
    enrich_session: bool = True
    redaction: RedactionPolicy | None = DEFAULT_POLICY
    """``None`` disables redaction. The default policy removes content (ADR-0004)."""
    max_traces: int = 10_000


class Pipeline:
    def __init__(self, config: PipelineConfig | None = None) -> None:
        self.config = config or PipelineConfig()
        mapping = self.config.mapping
        self.mapping = load_mapping(mapping) if isinstance(mapping, str) else mapping
        self.engine = RuleEngine(self.mapping)
        self.redactor = Redactor(self.config.redaction) if self.config.redaction else None
        self.states = TraceStateStore(self.config.max_traces)
        self.normalize_failures = 0

    def _process(self, span: Span, state: TraceState, report: Report | None) -> None:
        if self.config.normalize:
            try:
                self.engine.apply(span, state, report)
            except Exception:
                # Normalization is best effort; redaction below must still run.
                self.normalize_failures += 1
                logger.exception("agentic-observability-aws: normalization failed for a span")
        if self.config.enrich_session:
            session.enrich(span, state, report)
            session.observe(span, state)
        if self.redactor is not None:
            self.redactor.redact(span, report)

    def process_span(self, span: Span, report: Report | None = None) -> None:
        """Streaming: ``span`` has just ended. State for its trace is kept until its root ends."""
        self._process(span, self.states.get(span.trace_id), report)
        if span.is_root:
            self.states.discard(span.trace_id)

    def process_batch(self, batch: TraceBatch, report: Report | None = None) -> TraceBatch:
        """Offline: modifies ``batch`` in place and returns it."""
        for spans in batch.traces().values():
            state = TraceState()
            for span in end_order(spans):
                self._process(span, state, report)
        return batch
