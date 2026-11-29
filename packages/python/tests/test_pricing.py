"""B-04: versioned Bedrock price table, its generator, and cost estimates."""

from __future__ import annotations

import importlib.util
import json
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from conftest import REPO, load

from agentic_observability_aws.core import attributes as A
from agentic_observability_aws.core.specs import DEFAULT_PRICE_TABLE, available_price_tables
from agentic_observability_aws.integrations.bedrock import pricing
from agentic_observability_aws.processors.enricher.cost import CostEnricher, estimate
from agentic_observability_aws.processors.normalizer.engine import Report
from agentic_observability_aws.processors.pipeline import Pipeline, PipelineConfig

TABLE = pricing.load_price_table()


def test_default_table_is_the_newest_and_versioned() -> None:
    assert available_price_tables()[-1] == DEFAULT_PRICE_TABLE
    assert TABLE.id == DEFAULT_PRICE_TABLE
    assert TABLE.source["offer"] == "AmazonBedrock"
    assert TABLE.source["version"] in TABLE.id
    assert set(TABLE.regions) == {"us-east-1", "us-west-2"}


def test_known_list_prices() -> None:
    nova = TABLE.regions["us-east-1"].models["amazon.nova-pro-v1:0"]["regional"]
    assert (nova.input, nova.output) == (Decimal("0.8"), Decimal("3.2"))
    guard = TABLE.regions["us-east-1"].guardrail_per_1k_units
    assert guard["content_policy_units"] == Decimal("0.15")
    assert guard["word_policy_units"] == Decimal("0")


@pytest.mark.parametrize(
    ("model", "key"),
    [
        ("amazon.nova-pro-v1:0", ("amazon.nova-pro-v1:0", "regional")),
        ("us.amazon.nova-pro-v1:0", ("amazon.nova-pro-v1:0", "regional")),
        ("eu.amazon.nova-pro-v1:0", ("amazon.nova-pro-v1:0", "regional")),
        ("global.amazon.nova-2-lite-v1:0", ("amazon.nova-2-lite-v1:0", "global")),
        (
            "arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-pro-v1:0",
            ("amazon.nova-pro-v1:0", "regional"),
        ),
        (
            "arn:aws:bedrock:us-east-1:123456789012:inference-profile/us.amazon.nova-pro-v1:0",
            ("amazon.nova-pro-v1:0", "regional"),
        ),
    ],
)
def test_model_key(model: str, key: tuple[str, str]) -> None:
    assert pricing.model_key(model) == key


def test_estimate_tokens_with_cache() -> None:
    e = pricing.estimate_tokens(
        TABLE,
        "amazon.nova-pro-v1:0",
        "us-east-1",
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cache_read_tokens=1_000_000,
    )
    assert e.usd == Decimal("0.8") + Decimal("3.2") + Decimal("0.2")


def test_global_tier_uses_global_price() -> None:
    e = pricing.estimate_tokens(
        TABLE, "global.amazon.nova-2-lite-v1:0", "us-east-1", input_tokens=1_000_000
    )
    assert e.usd == Decimal("0.3")


@pytest.mark.parametrize(
    ("model", "region", "reason"),
    [
        ("amazon.nova-pro-v1:0", None, "no Region"),
        ("amazon.nova-pro-v1:0", "ap-south-1", "not in price table"),
        ("anthropic.claude-fixture-v1", "us-east-1", "model anthropic.claude-fixture-v1"),
        ("global.amazon.nova-pro-v1:0", "us-east-1", "no global price"),
    ],
)
def test_no_estimate_reasons(model: str, region: str | None, reason: str) -> None:
    e = pricing.estimate_tokens(TABLE, model, region, input_tokens=10)
    assert e.usd is None and reason in e.reason


def test_guardrail_estimate_and_unknown_unit() -> None:
    e = pricing.estimate_guardrail(TABLE, "us-west-2", {"topic_policy_units": 2000})
    assert e.usd == Decimal("0.3")
    bad = pricing.estimate_guardrail(TABLE, "us-west-2", {"brand_new_units": 1})
    assert bad.usd is None and "brand_new_units" in bad.reason


def test_cost_enricher_on_botocore_span_and_reports_once() -> None:
    batch = load("botocore/0.66b2/converse_success.json")
    (span,) = batch.spans()
    span.attributes["gen_ai.provider.name"] = "aws.bedrock"
    enricher = CostEnricher(TABLE)
    report = Report()
    assert enricher.enrich(span, report) is None  # fixture model is not priced
    assert enricher.enrich(span, report) is None
    assert [f.code for f in report.findings] == ["COST-NOT-ESTIMATED"]
    span.attributes["gen_ai.request.model"] = "meta.llama3-3-70b-instruct-v1:0"
    cost = enricher.enrich(span, report)
    # 42 in + 7 out at $0.72/M each (cloud.region us-east-1 from botocore)
    assert cost == Decimal(49) * Decimal("0.72") / Decimal(1_000_000)
    assert span.attributes[A.COST_ESTIMATE_USD] == pytest.approx(float(cost))


def test_non_bedrock_spans_are_not_priced() -> None:
    batch = load("strands/1.68.0/default/single_agent_tool.json")
    assert all(estimate(s, TABLE) is None for s in batch.spans())


def test_default_region_and_pipeline_trace_total() -> None:
    batch = load("botocore/0.66b2/converse_success.json")
    (span,) = batch.spans()
    del span.attributes["cloud.region"]
    span.attributes["gen_ai.request.model"] = "amazon.nova-micro-v1:0"
    report = Report()
    Pipeline(PipelineConfig(default_region="us-west-2", redaction=None)).process_batch(
        batch, report
    )
    assert span.attributes[A.COST_ESTIMATE_USD] > 0
    assert report.trace_costs[span.trace_id] > 0


def test_unknown_table_is_an_error() -> None:
    with pytest.raises(pricing.PricingError, match="not found"):
        pricing.load_price_table("aws-bedrock@00000000000000")


# --- generator --------------------------------------------------------------------------------


def _generator() -> ModuleType:
    path = REPO / "specifications/pricing/generate_aws_bedrock.py"
    spec = importlib.util.spec_from_file_location("generate_aws_bedrock", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _offer(products: list[tuple[str, str, str, str]]) -> dict[str, Any]:
    """(sku, model, inferenceType, usagetype) with price 0.001 per 1K tokens."""
    out: dict[str, Any] = {"products": {}, "terms": {"OnDemand": {}}}
    for sku, model, inference, usage in products:
        out["products"][sku] = {
            "attributes": {"model": model, "inferenceType": inference, "usagetype": usage}
        }
        out["terms"]["OnDemand"][sku] = {
            "t": {"priceDimensions": {"d": {"pricePerUnit": {"USD": "0.001"}, "unit": "1K tokens"}}}
        }
    return out


def test_generator_skips_tiers_and_fails_on_ambiguity() -> None:
    gen = _generator()
    offer = _offer(
        [
            ("a", "M", "Input tokens", "USE1-M-input-tokens"),
            ("b", "M", "Output tokens", "USE1-M-output-tokens"),
            ("c", "M", "Input tokens", "USE1-M-input-tokens-batch"),
            ("d", "M", "Input tokens", "USE1-M-input-tokens-custom-model"),
            ("e", "M", "Input tokens", "USE1-M-input-tokens-cross-region-global"),
        ]
    )
    out = gen.region_prices(offer, {"x.m-v1:0": "M"})
    assert out["models"]["x.m-v1:0"] == {
        "regional": {"input": "1.0", "output": "1.0"},
        "global": {"input": "1.0"},
    }
    offer = _offer(
        [
            ("a", "M", "Input tokens", "USE1-M-input-tokens"),
            ("b", "M", "Input tokens", "USE1-M2-input-tokens"),
            ("c", "M", "Output tokens", "USE1-M-output-tokens"),
        ]
    )
    with pytest.raises(SystemExit, match="cannot build price table"):
        gen.region_prices(offer, {"x.m-v1:0": "M"})


def test_checked_in_table_matches_its_model_list() -> None:
    spec = yaml.safe_load((REPO / "specifications/pricing/aws-bedrock-models.yaml").read_text())
    doc = yaml.safe_load((REPO / f"specifications/pricing/{DEFAULT_PRICE_TABLE}.yaml").read_text())
    priced = {m for r in doc["regions"].values() for m in r["models"]}
    assert priced == set(spec["models"])
    assert json.dumps(doc)  # plain data only


def test_price_table_files_are_in_wheel_spec_dirs() -> None:
    hook = (REPO / "packages/python/hatch_build.py").read_text()
    assert '"pricing"' in hook and '"reliability-models"' in hook
    assert Path(REPO / "specifications/pricing").is_dir()
