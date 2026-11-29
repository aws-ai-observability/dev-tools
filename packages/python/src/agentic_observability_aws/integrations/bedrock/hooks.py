"""Guardrail and Knowledge Base telemetry on botocore's Bedrock spans (B-01 to B-03).

The hooks add attributes to the spans opentelemetry-instrumentation-botocore creates for
``ApplyGuardrail``, ``Retrieve``, ``RetrieveAndGenerate``, ``Converse`` and ``InvokeModel``
(Phase 0 report §2.3). They never create spans.

What is recorded, and why the span stays an RPC span:

* semantic-conventions-genai v0.1.0 deprecates the ``gen_ai.retrieval.client`` span: calls to
  hosted retrieval services follow the RPC/database conventions. So ``Retrieve`` keeps its botocore
  span and gains ``aws.bedrock.knowledge_base.id``, ``gen_ai.data_source.id`` and
  ``gen_ai.retrieval.top_k``, plus toolkit counts and the top score.
* ``aws.bedrock.guardrail.id`` is the convention attribute. Version, source, action and policy
  units have no convention name and use the ``agentic_observability_aws.`` namespace.
* Request and response content (queries, passages, generated text) stays out of attributes.

``instrument()`` chains these hooks with any hooks already passed to ``BotocoreInstrumentor``
(by ADOT or the application), so it must run after botocore is instrumented.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from agentic_observability_aws.core import attributes as A

logger = logging.getLogger(__name__)

RUNTIME = "bedrock-runtime"
AGENT_RUNTIME = "bedrock-agent-runtime"
CONVERSE_OPS = frozenset({"Converse", "ConverseStream"})
INVOKE_OPS = frozenset({"InvokeModel", "InvokeModelWithResponseStream"})
RAG_OPS = frozenset({"RetrieveAndGenerate", "RetrieveAndGenerateStream"})
_MODEL_ARN = re.compile(r"^arn:aws[a-z-]*:bedrock:[^:]*:[^:]*:foundation-model/(?P<id>.+)$")
_CAMEL = re.compile(r"(?<!^)(?=[A-Z])")

Attributes = dict[str, Any]
Hook = Callable[..., None]


def _get(obj: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(obj, Mapping):
            return None
        obj = obj.get(key)
    return obj


def _snake(name: str) -> str:
    return _CAMEL.sub("_", name).lower()


def _model_id(model_arn: Any) -> str | None:
    if not isinstance(model_arn, str) or not model_arn:
        return None
    m = _MODEL_ARN.match(model_arn)
    return m.group("id") if m else model_arn


def _guardrail(identifier: Any, version: Any) -> Attributes:
    out: Attributes = {}
    if isinstance(identifier, str) and identifier:
        out[A.GUARDRAIL_ID] = identifier
    if isinstance(version, str) and version:
        out[A.GUARDRAIL_VERSION] = version
    return out


def _top_k(retrieval_configuration: Any) -> Attributes:
    for key in ("vectorSearchConfiguration", "managedSearchConfiguration"):
        n = _get(retrieval_configuration, key, "numberOfResults")
        if isinstance(n, int) and not isinstance(n, bool):
            return {A.RETRIEVAL_TOP_K: n}
    return {}


def _knowledge_base(kb_id: Any) -> Attributes:
    if not isinstance(kb_id, str) or not kb_id:
        return {}
    return {A.KNOWLEDGE_BASE_ID: kb_id, A.DATA_SOURCE_ID: kb_id}


def request_attributes(service: str, operation: str, params: Mapping[str, Any]) -> Attributes:
    """Attributes derived from the API parameters. Pure: no span, no I/O."""
    out: Attributes = {}
    if service == RUNTIME:
        if operation == "ApplyGuardrail":
            out.update(
                _guardrail(params.get("guardrailIdentifier"), params.get("guardrailVersion"))
            )
            if isinstance(params.get("source"), str):
                out[A.GUARDRAIL_SOURCE] = params["source"]
        elif operation in CONVERSE_OPS:
            cfg = params.get("guardrailConfig")
            out.update(_guardrail(_get(cfg, "guardrailIdentifier"), _get(cfg, "guardrailVersion")))
        elif operation in INVOKE_OPS:
            out.update(
                _guardrail(params.get("guardrailIdentifier"), params.get("guardrailVersion"))
            )
    elif service == AGENT_RUNTIME:
        if operation == "Retrieve":
            out.update(_knowledge_base(params.get("knowledgeBaseId")))
            out.update(_top_k(params.get("retrievalConfiguration")))
            cfg = params.get("guardrailConfiguration")
            out.update(_guardrail(_get(cfg, "guardrailId"), _get(cfg, "guardrailVersion")))
        elif operation in RAG_OPS:
            cfg = params.get("retrieveAndGenerateConfiguration")
            kb = _get(cfg, "knowledgeBaseConfiguration")
            ext = _get(cfg, "externalSourcesConfiguration")
            source = kb if isinstance(kb, Mapping) else ext
            out.update(_knowledge_base(_get(kb, "knowledgeBaseId")))
            out.update(_top_k(_get(kb, "retrievalConfiguration")))
            model = _model_id(_get(source, "modelArn"))
            if model:
                out[A.REQUEST_MODEL] = model
            g = _get(source, "generationConfiguration", "guardrailConfiguration")
            out.update(_guardrail(_get(g, "guardrailId"), _get(g, "guardrailVersion")))
            if isinstance(params.get("sessionId"), str):
                out[A.CONVERSATION_ID] = params["sessionId"]
        else:
            return out
    else:
        return out
    # botocore's own extension already names the provider for Converse and InvokeModel.
    if (out and service == AGENT_RUNTIME) or operation == "ApplyGuardrail":
        out.setdefault(A.PROVIDER, "aws.bedrock")
    return out


def _guardrail_action(action: Any) -> Attributes:
    if not isinstance(action, str) or not action:
        return {}
    return {
        A.GUARDRAIL_ACTION: action,
        A.GUARDRAIL_INTERVENED: action in ("GUARDRAIL_INTERVENED", "INTERVENED"),
    }


def response_attributes(service: str, operation: str, result: Any) -> Attributes:
    """Attributes derived from the parsed response (or error response). Pure."""
    if not isinstance(result, Mapping) or "Error" in result:
        return {}
    out: Attributes = {}
    if service == RUNTIME:
        if operation == "ApplyGuardrail":
            out.update(_guardrail_action(result.get("action")))
            usage = result.get("usage")
            if isinstance(usage, Mapping):
                for key, value in usage.items():
                    if isinstance(value, int) and not isinstance(value, bool):
                        out[A.GUARDRAIL_USAGE_PREFIX + _snake(key)] = value
        elif operation == "Converse":
            if result.get("stopReason") == "guardrail_intervened":
                out[A.GUARDRAIL_INTERVENED] = True
    elif service == AGENT_RUNTIME:
        if operation == "Retrieve":
            results = result.get("retrievalResults")
            if isinstance(results, list):
                out[A.RETRIEVAL_RESULT_COUNT] = len(results)
                scores = [
                    r["score"]
                    for r in results
                    if isinstance(r, Mapping) and isinstance(r.get("score"), int | float)
                ]
                if scores:
                    out[A.RETRIEVAL_TOP_SCORE] = float(max(scores))
            out.update(_guardrail_action(result.get("guardrailAction")))
        elif operation == "RetrieveAndGenerate":
            citations = result.get("citations")
            if isinstance(citations, list):
                out[A.RETRIEVAL_CITATION_COUNT] = len(citations)
                out[A.RETRIEVAL_RESULT_COUNT] = sum(
                    len(c.get("retrievedReferences") or [])
                    for c in citations
                    if isinstance(c, Mapping)
                )
            out.update(_guardrail_action(result.get("guardrailAction")))
            if isinstance(result.get("sessionId"), str):
                out[A.CONVERSATION_ID] = result["sessionId"]
    return out


def request_hook(span: Any, service: str, operation: str, params: Any) -> None:
    if span is None or not span.is_recording() or not isinstance(params, Mapping):
        return
    attrs = request_attributes(service, operation, params)
    if attrs:
        span.set_attributes(attrs)


def response_hook(span: Any, service: str, operation: str, result: Any) -> None:
    if span is None or not span.is_recording():
        return
    attrs = response_attributes(service, operation, result)
    if attrs:
        span.set_attributes(attrs)


def _chain(previous: Hook | None, ours: Hook) -> Hook:
    if previous is None:
        return ours

    def chained(*args: Any) -> None:
        try:
            previous(*args)
        finally:
            try:
                ours(*args)
            except Exception:
                logger.exception("agentic-observability-aws: Bedrock hook failed")

    chained.__wrapped__ = previous  # type: ignore[attr-defined]
    chained._aoa_hook = True  # type: ignore[attr-defined]
    return chained


def _safe(fn: Hook) -> Hook:
    def safe(*args: Any) -> None:
        try:
            fn(*args)
        except Exception:
            logger.exception("agentic-observability-aws: Bedrock hook failed")

    safe._aoa_hook = True  # type: ignore[attr-defined]
    return safe


def _is_ours(hook: Any) -> bool:
    return bool(getattr(hook, "_aoa_hook", False))


@dataclass
class InstrumentResult:
    status: str
    """``installed``, ``already_installed``, ``botocore_not_instrumented`` or ``unavailable``."""
    detail: str = ""


def instrument(*, instrument_botocore: bool = False, **botocore_kwargs: Any) -> InstrumentResult:
    """Add the Bedrock hooks to the (singleton) ``BotocoreInstrumentor``.

    If botocore is not instrumented yet, nothing is changed unless ``instrument_botocore=True``, in
    which case it is instrumented here with ``botocore_kwargs`` and the hooks.
    """
    try:
        from opentelemetry.instrumentation.botocore import BotocoreInstrumentor
    except ImportError:
        return InstrumentResult(
            "unavailable", "install opentelemetry-instrumentation-botocore (extra 'bedrock')"
        )
    inst = BotocoreInstrumentor()  # type: ignore[no-untyped-call]
    if not inst.is_instrumented_by_opentelemetry:
        if not instrument_botocore:
            return InstrumentResult(
                "botocore_not_instrumented",
                "instrument botocore first (ADOT does this) or pass instrument_botocore=True",
            )
        inst.instrument(
            request_hook=_chain(botocore_kwargs.pop("request_hook", None), _safe(request_hook)),
            response_hook=_chain(botocore_kwargs.pop("response_hook", None), _safe(response_hook)),
            **botocore_kwargs,
        )
        return InstrumentResult("installed", "botocore instrumented with the Bedrock hooks")
    if _is_ours(inst.request_hook) and _is_ours(inst.response_hook):
        return InstrumentResult("already_installed")
    inst.request_hook = _chain(inst.request_hook, _safe(request_hook))
    inst.response_hook = _chain(inst.response_hook, _safe(response_hook))
    return InstrumentResult("installed", "chained onto the existing botocore instrumentation")


def installed() -> bool:
    try:
        from opentelemetry.instrumentation.botocore import BotocoreInstrumentor
    except ImportError:
        return False
    inst = BotocoreInstrumentor()  # type: ignore[no-untyped-call]
    return bool(inst.is_instrumented_by_opentelemetry and _is_ours(inst.request_hook))
