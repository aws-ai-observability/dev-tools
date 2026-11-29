"""Versioned Bedrock price table and cost estimates (backlog B-04).

The table is generated from the public AWS Price List (``specifications/pricing``) and identified
by the offer version, for example ``aws-bedrock@20261129014822``. Every estimate written to a span
carries that ID, so a number can always be traced back to the prices it used.

Estimates use on-demand list prices.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cache
from typing import Any

import yaml

from agentic_observability_aws.core.specs import DEFAULT_PRICE_TABLE, pricing_path

MILLION = Decimal(1_000_000)
THOUSAND = Decimal(1_000)
# Cross-Region inference profile prefixes. Geographic profiles bill at the source Region's
# on-demand price; ``global.`` profiles have their own price.
GEO_PREFIXES = frozenset({"us", "eu", "apac", "jp", "au", "ca", "us-gov"})
GLOBAL_PREFIX = "global"
_ARN = re.compile(
    r"^arn:aws[a-z-]*:bedrock:[^:]*:[^:]*:(?:foundation-model|inference-profile)/(.+)$"
)


class PricingError(ValueError):
    pass


@dataclass(frozen=True)
class TokenPrices:
    """USD per 1,000,000 tokens."""

    input: Decimal
    output: Decimal
    cache_read: Decimal | None = None
    cache_write: Decimal | None = None


@dataclass(frozen=True)
class RegionPrices:
    models: dict[str, dict[str, TokenPrices]] = field(default_factory=dict)
    """model ID → tier (``regional`` / ``global``) → prices."""
    guardrail_per_1k_units: dict[str, Decimal] = field(default_factory=dict)


@dataclass(frozen=True)
class PriceTable:
    id: str
    currency: str
    regions: dict[str, RegionPrices]
    source: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Estimate:
    usd: Decimal | None
    reason: str = ""
    """Explanation when ``usd`` is ``None``; empty otherwise."""


def model_key(model: str) -> tuple[str, str]:
    """``us.amazon.nova-pro-v1:0`` → (``amazon.nova-pro-v1:0``, ``regional``).

    ARNs of foundation models and inference profiles are reduced to their ID first.
    """
    m = _ARN.match(model)
    model = m.group(1) if m else model
    head, _, rest = model.partition(".")
    if rest and head == GLOBAL_PREFIX:
        return rest, "global"
    if rest and head in GEO_PREFIXES:
        return rest, "regional"
    return model, "regional"


def _dec(value: Any, where: str) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception as exc:
        raise PricingError(f"{where}: not a number: {value!r}") from exc


def parse_price_table(doc: Any) -> PriceTable:
    if not isinstance(doc, dict) or doc.get("schema_version") != 1:
        raise PricingError("price table: expected schema_version 1")
    regions: dict[str, RegionPrices] = {}
    for region, body in (doc.get("regions") or {}).items():
        models: dict[str, dict[str, TokenPrices]] = {}
        for model_id, tiers in (body.get("models") or {}).items():
            models[model_id] = {}
            for tier, p in tiers.items():
                where = f"{region}/{model_id}/{tier}"
                if "input" not in p or "output" not in p:
                    continue
                models[model_id][tier] = TokenPrices(
                    input=_dec(p["input"], where),
                    output=_dec(p["output"], where),
                    cache_read=_dec(p["cache_read"], where) if "cache_read" in p else None,
                    cache_write=_dec(p["cache_write"], where) if "cache_write" in p else None,
                )
        guardrail = {
            k: _dec(v, f"{region}/guardrail/{k}")
            for k, v in (body.get("guardrail_per_1k_units") or {}).items()
        }
        regions[region] = RegionPrices(models, guardrail)
    return PriceTable(
        id=str(doc.get("id", "")),
        currency=str(doc.get("currency", "USD")),
        regions=regions,
        source=dict(doc.get("source") or {}),
    )


@cache
def load_price_table(table: str = DEFAULT_PRICE_TABLE) -> PriceTable:
    path = pricing_path(table)
    if not path.exists():
        raise PricingError(f"price table not found: {path}")
    return parse_price_table(yaml.safe_load(path.read_text()))


def estimate_tokens(
    table: PriceTable,
    model: str,
    region: str | None,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> Estimate:
    """Token cost. Bedrock reports cache reads and writes separately from ``inputTokens``, so each
    count is priced once. Cache tokens without a cache price are priced as input tokens."""
    if not region:
        return Estimate(None, "no Region on the span or in the configuration")
    prices = table.regions.get(region)
    if prices is None:
        return Estimate(None, f"Region {region} is not in price table {table.id}")
    key, tier = model_key(model)
    tiers = prices.models.get(key)
    if tiers is None:
        return Estimate(None, f"model {key} is not in price table {table.id}")
    p = tiers.get(tier)
    if p is None:
        return Estimate(None, f"no {tier} price for {key} in {region}")
    cost = (
        input_tokens * p.input
        + output_tokens * p.output
        + cache_read_tokens * (p.cache_read if p.cache_read is not None else p.input)
        + cache_write_tokens * (p.cache_write if p.cache_write is not None else p.input)
    ) / MILLION
    return Estimate(cost)


def estimate_guardrail(table: PriceTable, region: str | None, usage: dict[str, int]) -> Estimate:
    """ApplyGuardrail cost from its policy units (snake_case keys of the ``usage`` field)."""
    if not region:
        return Estimate(None, "no Region on the span or in the configuration")
    prices = table.regions.get(region)
    if prices is None:
        return Estimate(None, f"Region {region} is not in price table {table.id}")
    unknown = sorted(k for k, v in usage.items() if v and k not in prices.guardrail_per_1k_units)
    if unknown:
        return Estimate(None, f"no price for guardrail units {', '.join(unknown)}")
    cost = sum(
        (Decimal(v) * prices.guardrail_per_1k_units.get(k, Decimal(0)) for k, v in usage.items()),
        Decimal(0),
    )
    return Estimate(cost / THOUSAND)
