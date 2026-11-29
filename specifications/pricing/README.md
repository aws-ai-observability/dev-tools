# Pricing

Versioned price tables for cost estimates (backlog B-04). Each table is named after the AWS Price
List offer version it was generated from, and that name is written next to every estimate
(`agentic_observability_aws.cost.price_table`), so an estimate can always be traced to its prices.

| File | What it is |
|---|---|
| [`aws-bedrock-models.yaml`](aws-bedrock-models.yaml) | Curated Bedrock model IDs and their Price List product names, plus the Regions to include |
| [`generate_aws_bedrock.py`](generate_aws_bedrock.py) | Builds a table from the public Price List bulk files (no AWS account or credentials) |
| `aws-bedrock@<version>.yaml` | Generated table. The newest one is the default (`DEFAULT_PRICE_TABLE` in `core/specs.py`) |

```bash
uv run --project packages/python python specifications/pricing/generate_aws_bedrock.py
```

The generator is strict: for every listed model and Region it takes the on-demand price whose
usage type has no tier marker (batch, flex, priority, custom model, latency optimized,
provisioned), and it fails rather than guess when a price is ambiguous. `cross-region-global`
usage types become the `global` tier, used for `global.` inference profiles; geographic profiles
(`us.`, `eu.`, …) use the Region's price.

An estimate covers input, output, cache-read and cache-write tokens on model spans, and policy
units on `ApplyGuardrail` spans, at on-demand list prices. `COST-NOT-ESTIMATED` notes name the
model and Region of any span priced outside the table.
