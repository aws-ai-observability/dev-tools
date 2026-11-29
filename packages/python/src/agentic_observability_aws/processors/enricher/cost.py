"""Cost estimate attributes for Bedrock spans (backlog B-04).

Model spans (``gen_ai.provider.name = aws.bedrock`` with token usage) and ``ApplyGuardrail`` spans
(with policy-unit usage from the Bedrock hooks) get:

* ``agentic_observability_aws.cost.estimate_usd``: the estimate, as a double
* ``agentic_observability_aws.cost.price_table``: the price table it came from

Spans priced outside the table get a ``COST-NOT-ESTIMATED`` note, once per model and Region.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from agentic_observability_aws.core import attributes as A
from agentic_observability_aws.core.findings import Finding, Severity
from agentic_observability_aws.core.model import Span
from agentic_observability_aws.integrations.bedrock.pricing import (
    Estimate,
    PriceTable,
    estimate_guardrail,
    estimate_tokens,
)

RULE_ID = "estimate-cost"
BEDROCK = "aws.bedrock"
MODEL_OPERATIONS = frozenset({"chat", "text_completion", "generate_content", "embeddings"})


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def region_of(span: Span, default: str | None = None) -> str | None:
    for attrs in (span.attributes, span.resource.attributes):
        r = attrs.get(A.CLOUD_REGION)
        if isinstance(r, str) and r:
            return r
    return default


def guardrail_usage(span: Span) -> dict[str, int]:
    n = len(A.GUARDRAIL_USAGE_PREFIX)
    return {
        k[n:]: _int(v) for k, v in span.attributes.items() if k.startswith(A.GUARDRAIL_USAGE_PREFIX)
    }


def estimate(span: Span, table: PriceTable, default_region: str | None = None) -> Estimate | None:
    """``None`` when the span is not something the toolkit prices."""
    if span.attributes.get(A.PROVIDER) != BEDROCK:
        return None
    region = region_of(span, default_region)
    usage = guardrail_usage(span)
    if usage:
        return estimate_guardrail(table, region, usage)
    if span.operation not in MODEL_OPERATIONS:
        return None
    tokens = {
        "input_tokens": _int(span.attributes.get(A.INPUT_TOKENS)),
        "output_tokens": _int(span.attributes.get(A.OUTPUT_TOKENS)),
        "cache_read_tokens": _int(span.attributes.get(A.CACHE_READ_TOKENS)),
        "cache_write_tokens": _int(span.attributes.get(A.CACHE_WRITE_TOKENS)),
    }
    if not any(tokens.values()):
        return None
    model = span.attributes.get(A.REQUEST_MODEL)
    if not isinstance(model, str) or not model:
        return Estimate(None, "no gen_ai.request.model")
    return estimate_tokens(table, model, region, **tokens)


class CostEnricher:
    def __init__(self, table: PriceTable, default_region: str | None = None) -> None:
        self.table = table
        self.default_region = default_region
        self._reported: set[tuple[str, str]] = set()

    def enrich(self, span: Span, report: Any = None) -> Decimal | None:
        result = estimate(span, self.table, self.default_region)
        if result is None:
            return None
        if result.usd is None:
            self._report_missing(span, result.reason, report)
            return None
        value = float(round(result.usd, 10))
        if (
            span.attributes.get(A.COST_ESTIMATE_USD) != value
            or span.attributes.get(A.COST_PRICE_TABLE) != self.table.id
        ):
            span.attributes[A.COST_ESTIMATE_USD] = value
            span.attributes[A.COST_PRICE_TABLE] = self.table.id
            if report is not None:
                report.change(RULE_ID, "set", span, attribute=A.COST_ESTIMATE_USD)
        return result.usd

    def _report_missing(self, span: Span, reason: str, report: Any) -> None:
        model = str(span.attributes.get(A.REQUEST_MODEL, ""))
        key = (model, reason)
        if report is None or key in self._reported:
            return
        self._reported.add(key)
        report.findings.append(
            Finding(
                code="COST-NOT-ESTIMATED",
                severity=Severity.INFO,
                check="cost",
                message=f"no cost estimate: {reason}",
                trace_id=span.trace_id,
                span_id=span.span_id,
                span_name=span.name,
                context={"price_table": self.table.id, "model": model},
            )
        )
