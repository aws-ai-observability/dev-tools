# Specifications

Data, not code. One set of mapping files drives the Python processor, the CLI and the generated
Collector OTTL (ADR-0003).

| Folder | Contents |
|---|---|
| `semantic-conventions/` | The targeted convention versions ([target.yaml](semantic-conventions/target.yaml)) |
| `attribute-mappings/` | `source@version-range → profile@convention-version` mapping files; each must cite a fixture |
| `telemetry-schemas/` | JSON Schemas for mapping files and validation profiles |
| `reliability-models/` | Error classes and failure taxonomy (v0.2), SLI definitions (v0.6) |
| `pricing/` | Versioned Bedrock price tables generated from the AWS Price List ([README](pricing/README.md)) |

Every mapping rule cites a fixture in `tests/fixtures/` and the contract test that pins it.
