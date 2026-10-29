# Semantic conventions

The toolkit targets **semantic-conventions-genai v0.1.0** (on core semconv **v1.45.0**). See
[target.yaml](target.yaml).

Why this version: since core semconv v1.42.0, GenAI attributes in the core registry are deprecated
with "Moved to the OpenTelemetry GenAI semantic conventions repository"
(`opentelemetry-semantic-conventions` 0.66b2). v0.1.0 is that repository's first and only release.

Breaking changes in v0.1.0 that affect the captured sources (`tests/fixtures/`):

| v0.1.0 change | Strands 1.68.0 | botocore 0.66b2 |
|---|---|---|
| `gen_ai.system` → `gen_ai.provider.name` | default mode emits `gen_ai.system` | emits `gen_ai.system` |
| `gen_ai.usage.cache_creation.input_tokens` → `cache_write.input_tokens` | emits the old name in both modes | n/a |
| Cache usage removed from internal `invoke_agent` span | present on agent span | n/a |
| JSON-schema attributes need structured values, not JSON strings | `gen_ai.system_instructions`, `gen_ai.agent.tools` are JSON strings | n/a |
| `gen_ai.client.token.usage` histogram replaced by `gen_ai.client.inference.operation.{input,output}_tokens` | n/a | emits the old histogram |
| `gen_ai.client.operation.duration` no longer used for inference → `gen_ai.client.inference.duration` | n/a | emits the old histogram |

Long-deprecated names that Strands still emits in both modes: `gen_ai.usage.prompt_tokens` and
`gen_ai.usage.completion_tokens`.
