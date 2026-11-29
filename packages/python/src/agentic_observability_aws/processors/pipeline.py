"""normalize → enrich → classify → redact, for one span at a time or for a whole batch.

The in-process exporter wrapper feeds spans as they are exported. The CLI replays each trace of a
batch in end order through a fresh state, so both see the same results (ADR-0003).

Order matters: error classification, the tool-argument fingerprint and failure evidence read
exception events and tool arguments, so they run before redaction removes those.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal

from agentic_observability_aws.core import attributes as A
from agentic_observability_aws.core.model import Span, TraceBatch, end_order
from agentic_observability_aws.core.specs import DEFAULT_MAPPING, DEFAULT_PRICE_TABLE
from agentic_observability_aws.integrations.bedrock.pricing import load_price_table
from agentic_observability_aws.processors.enricher import errors, fingerprint, session
from agentic_observability_aws.processors.enricher.cost import CostEnricher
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
from agentic_observability_aws.reliability.failure import taxonomy

logger = logging.getLogger(__name__)

TAXONOMY_RULE = "classify-failure"


@dataclass(frozen=True)
class PipelineConfig:
    mapping: str | MappingFile = DEFAULT_MAPPING
    normalize: bool = True
    enrich_session: bool = True
    classify_errors: bool = True
    """Set ``agentic_observability_aws.error.class`` on failed spans (B-05)."""
    failure_taxonomy: bool = True
    """Set the failure category on the root span of each failing trace (A-02)."""
    fingerprint_tools: bool = True
    """Keep a content-free fingerprint of tool arguments through redaction (V-16)."""
    cost: bool = True
    """Set cost estimates on Bedrock model and guardrail spans (B-04)."""
    price_table: str = DEFAULT_PRICE_TABLE
    default_region: str | None = None
    """Region for cost estimates when neither the span nor its resource has ``cloud.region``."""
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
        self.costs = (
            CostEnricher(load_price_table(self.config.price_table), self.config.default_region)
            if self.config.cost
            else None
        )
        self.error_classes = errors.load_error_classes()
        self.taxonomy = taxonomy.load_taxonomy()
        self.states = TraceStateStore(self.config.max_traces)
        self.normalize_failures = 0
        self.enrich_failures = 0

    def _classify(self, span: Span, state: TraceState, report: Report | None) -> None:
        error_class = errors.classify(span, self.error_classes)
        if self.config.classify_errors:
            errors.enrich(span, error_class, report)
        if error_class is not None:
            state.error_classes[span.span_id] = error_class
        digest = (
            fingerprint.enrich(span, report)
            if self.config.fingerprint_tools
            else fingerprint.fingerprint(span)
        )
        if not self.config.failure_taxonomy:
            return
        if taxonomy.is_failure(span, error_class):
            state.failed = True
        state.evidence += taxonomy.span_evidence(span, error_class, self.taxonomy)
        if digest is not None:
            key = (str(span.attributes.get(A.TOOL_NAME, "")), digest)
            state.tool_calls[key] += 1
            if state.tool_calls[key] == self.taxonomy.repeated_tool_call_threshold:
                state.failed = True
                state.loops[key] = span

    def _diagnose(self, span: Span, state: TraceState, report: Report | None) -> None:
        if self.config.failure_taxonomy:
            loops = [
                taxonomy.repeated_call_evidence(at, state.tool_calls[key])
                for key, at in state.loops.items()
            ]
            diagnosis = taxonomy.diagnose(
                span.trace_id,
                state.evidence + loops,
                failed=state.failed,
                root=span,
                error_classes=state.error_classes,
                taxonomy=self.taxonomy,
            )
            if diagnosis is not None:
                values = {
                    A.FAILURE_CATEGORY: diagnosis.category,
                    A.FAILURE_CONFIDENCE: diagnosis.confidence,
                    A.FAILURE_SPAN_ID: diagnosis.span_id,
                }
                if any(span.attributes.get(k) != v for k, v in values.items()):
                    span.attributes.update(values)
                    if report is not None:
                        report.change(TAXONOMY_RULE, "set", span, category=diagnosis.category)
                if report is not None:
                    report.diagnoses.append(diagnosis)
        if report is not None and state.cost is not None:
            report.trace_costs[span.trace_id] = (
                report.trace_costs.get(span.trace_id, Decimal(0)) + state.cost
            )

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
        try:
            self._classify(span, state, report)
            if self.costs is not None:
                cost = self.costs.enrich(span, report)
                if cost is not None:
                    state.cost = (state.cost or Decimal(0)) + cost
            if span.is_root:
                self._diagnose(span, state, report)
        except Exception:
            self.enrich_failures += 1
            logger.exception("agentic-observability-aws: enrichment failed for a span")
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
