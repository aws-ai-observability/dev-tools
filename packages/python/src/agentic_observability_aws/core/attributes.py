"""Attribute names the toolkit writes.

Convention names come from semantic-conventions-genai v0.1.0 where one exists
(``aws.bedrock.guardrail.id``, ``aws.bedrock.knowledge_base.id``, ``gen_ai.data_source.id``,
``gen_ai.retrieval.top_k``). Everything else is in the ``agentic_observability_aws.`` namespace so
it is never mistaken for a convention attribute.
"""

from __future__ import annotations

NS = "agentic_observability_aws."

# Convention attributes (semantic-conventions-genai v0.1.0).
PROVIDER = "gen_ai.provider.name"
REQUEST_MODEL = "gen_ai.request.model"
OPERATION = "gen_ai.operation.name"
CONVERSATION_ID = "gen_ai.conversation.id"
DATA_SOURCE_ID = "gen_ai.data_source.id"
RETRIEVAL_TOP_K = "gen_ai.retrieval.top_k"
FINISH_REASONS = "gen_ai.response.finish_reasons"
INPUT_TOKENS = "gen_ai.usage.input_tokens"
OUTPUT_TOKENS = "gen_ai.usage.output_tokens"
CACHE_READ_TOKENS = "gen_ai.usage.cache_read.input_tokens"
CACHE_WRITE_TOKENS = "gen_ai.usage.cache_write.input_tokens"
TOOL_NAME = "gen_ai.tool.name"
TOOL_STATUS = "gen_ai.tool.status"
GUARDRAIL_ID = "aws.bedrock.guardrail.id"
KNOWLEDGE_BASE_ID = "aws.bedrock.knowledge_base.id"
ERROR_TYPE = "error.type"
SESSION_ID = "session.id"
CLOUD_REGION = "cloud.region"

# Toolkit attributes.
GUARDRAIL_VERSION = NS + "bedrock.guardrail.version"
GUARDRAIL_SOURCE = NS + "bedrock.guardrail.source"
GUARDRAIL_ACTION = NS + "bedrock.guardrail.action"
GUARDRAIL_INTERVENED = NS + "bedrock.guardrail.intervened"
GUARDRAIL_USAGE_PREFIX = NS + "bedrock.guardrail.usage."
RETRIEVAL_RESULT_COUNT = NS + "retrieval.result_count"
RETRIEVAL_TOP_SCORE = NS + "retrieval.top_score"
RETRIEVAL_CITATION_COUNT = NS + "retrieval.citation_count"
COST_ESTIMATE_USD = NS + "cost.estimate_usd"
COST_PRICE_TABLE = NS + "cost.price_table"
ERROR_CLASS = NS + "error.class"
FAILURE_CATEGORY = NS + "failure.category"
FAILURE_CONFIDENCE = NS + "failure.confidence"
FAILURE_SPAN_ID = NS + "failure.span_id"
TOOL_CALL_FINGERPRINT = NS + "tool.call.fingerprint"
