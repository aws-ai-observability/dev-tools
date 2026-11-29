"""Generate ``aws-bedrock@<version>.yaml`` from the public AWS Price List offer ``AmazonBedrock``.

The Price List bulk files need no AWS account or credentials. Usage, from the repository root:

    uv run --project packages/python python specifications/pricing/generate_aws_bedrock.py
    uv run --project packages/python python specifications/pricing/generate_aws_bedrock.py \
        --offers-dir /tmp/offers   # reuse <region>.json files downloaded earlier

Model selection is strict: for each model in ``aws-bedrock-models.yaml`` the script takes the
on-demand price whose usage type carries no tier marker (batch, flex, priority, custom model,
latency optimized, provisioned), and stops with a clear message on any ambiguous match.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
BASE = "https://pricing.us-east-1.amazonaws.com"
INDEX = f"{BASE}/offers/v1.0/aws/AmazonBedrock/current/region_index.json"

TOKEN_TYPES = {
    "input tokens": "input",
    "output tokens": "output",
    "prompt cache read input tokens": "cache_read",
    "prompt cache write input tokens": "cache_write",
}
TIER_MARKERS = (
    "batch",
    "flex",
    "priority",
    "custom-model",
    "latency-optimized",
    "provisioned",
    "mantle",
    "reserved",
)
GLOBAL = "-cross-region-global"
# ApplyGuardrail ``usage`` field → Price List usage-type suffix.
GUARDRAIL_UNITS = {
    "topic_policy_units": "Guardrail-TopicPolicyUnitsConsumed",
    "content_policy_units": "Guardrail-ContentPolicyUnitsConsumed",
    "content_policy_image_units": "Guardrail-ContentPolicyImageUnitsConsumed",
    "word_policy_units": "Guardrail-WordPolicyUnitsConsumed",
    "sensitive_information_policy_units": "Guardrail-SensitiveInformationPolicyPaidUnitsConsumed",
    "sensitive_information_policy_free_units": (
        "Guardrail-SensitiveInformationPolicyFreeUnitsConsumed"
    ),
    "contextual_grounding_policy_units": "Guardrail-ContextualGroundingPolicyUnitsConsumed",
    "automated_reasoning_policy_units": "Guardrail-AutomatedReasoningPolicyUnitsConsumed",
}
PER_MILLION = Decimal(1_000_000)
PER_THOUSAND = Decimal(1_000)


def fetch(url: str) -> Any:
    with urllib.request.urlopen(url, timeout=120) as resp:  # noqa: S310 - fixed https URL
        return json.load(resp)


def usd(terms: dict[str, Any], sku: str) -> tuple[Decimal, str]:
    for term in terms.get(sku, {}).values():
        for dim in term["priceDimensions"].values():
            return Decimal(dim["pricePerUnit"]["USD"]), dim["unit"]
    raise KeyError(sku)


def fmt(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    return text if "." in text else f"{text}.0"


def region_prices(offer: dict[str, Any], models: dict[str, str]) -> dict[str, Any]:
    terms = offer["terms"]["OnDemand"]
    by_name: dict[str, dict[tuple[str, str], list[tuple[str, str]]]] = {}
    guardrail: dict[str, str] = {}
    for sku, product in offer["products"].items():
        a = product["attributes"]
        usage = a["usagetype"]
        suffix = usage.split("-", 1)[1] if "-" in usage else usage
        for key, wanted in GUARDRAIL_UNITS.items():
            if suffix == wanted:
                price, unit = usd(terms, sku)
                # Guardrail prices are per text unit (or image); store per 1,000 units.
                guardrail[key] = fmt(price * PER_THOUSAND)
                del unit
        kind = TOKEN_TYPES.get((a.get("inferenceType") or "").strip().lower())
        if kind is None or "model" not in a:
            continue
        lowered = usage.lower()
        tier = "global" if lowered.endswith(GLOBAL) else "regional"
        rest = lowered[: -len(GLOBAL)] if tier == "global" else lowered
        if any(m in rest for m in TIER_MARKERS) or "cross-region" in rest:
            continue
        by_name.setdefault(a["model"], {}).setdefault((tier, kind), []).append((sku, usage))

    out_models: dict[str, Any] = {}
    errors: list[str] = []
    for model_id, name in sorted(models.items()):
        entries = by_name.get(name, {})
        tiers: dict[str, dict[str, str]] = {}
        for (tier, kind), candidates in sorted(entries.items()):
            if len(candidates) != 1:
                errors.append(f"{model_id} ({name}) {tier} {kind}: {[c[1] for c in candidates]}")
                continue
            price, unit = usd(terms, candidates[0][0])
            if unit != "1K tokens":
                errors.append(f"{model_id} {tier} {kind}: unexpected unit {unit!r}")
                continue
            tiers.setdefault(tier, {})[kind] = fmt(price * PER_THOUSAND)
        regional = tiers.get("regional", {})
        if "input" not in regional or "output" not in regional:
            continue  # not sold on demand in this region
        out_models[model_id] = tiers
    if errors:
        raise SystemExit("cannot build price table:\n  " + "\n  ".join(errors))
    return {"models": out_models, "guardrail_per_1k_units": dict(sorted(guardrail.items()))}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--offers-dir", type=Path, help="read <region>.json from here if present")
    parser.add_argument("--out-dir", type=Path, default=HERE)
    args = parser.parse_args()

    spec = yaml.safe_load((HERE / "aws-bedrock-models.yaml").read_text())
    index = fetch(INDEX)
    regions: dict[str, Any] = {}
    version = publication = ""
    for region in spec["regions"]:
        cached = args.offers_dir / f"{region}.json" if args.offers_dir else None
        if cached and cached.exists():
            offer = json.loads(cached.read_text())
        else:
            offer = fetch(BASE + index["regions"][region]["currentVersionUrl"])
        if version and offer["version"] != version:
            raise SystemExit(f"{region} offer version {offer['version']} != {version}")
        version, publication = offer["version"], offer["publicationDate"]
        regions[region] = region_prices(offer, spec["models"])
    unmatched = sorted(
        m for m in spec["models"] if not any(m in r["models"] for r in regions.values())
    )
    if unmatched:
        raise SystemExit(f"no price found in any region for: {unmatched}")

    table = {
        "schema_version": 1,
        "id": f"aws-bedrock@{version}",
        "currency": "USD",
        "units": {
            "tokens": "USD per 1,000,000 tokens",
            "guardrail": "USD per 1,000 text units (images for content_policy_image_units)",
        },
        "source": {
            "offer": "AmazonBedrock",
            "version": version,
            "publication_date": publication,
            "url": f"{BASE}/offers/v1.0/aws/AmazonBedrock/{version}/<region>/index.json",
            "generated_by": "specifications/pricing/generate_aws_bedrock.py",
        },
        "notes": "On-demand list prices. Costs computed from this table are labelled estimates.",
        "regions": regions,
    }
    out = args.out_dir / f"aws-bedrock@{version}.yaml"
    out.write_text(
        "# Generated by generate_aws_bedrock.py from the AWS Price List. Do not edit.\n"
        + yaml.safe_dump(table, sort_keys=False, width=100)
    )
    print(out, file=sys.stderr)


if __name__ == "__main__":
    main()
