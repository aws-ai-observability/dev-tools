# Telemetry schemas

| File | Validates |
|---|---|
| [attribute-mapping.schema.json](attribute-mapping.schema.json) | `attribute-mappings/*.yaml` (ADR-0003) |

`attribute-mapping.schema.json` is generated from the Python loader's models
(`agentic_observability_aws.processors.normalizer.mapping.mapping_json_schema()`); a test fails
when the two drift. Validation-profile files arrive with configurable profiles (v0.2+).
