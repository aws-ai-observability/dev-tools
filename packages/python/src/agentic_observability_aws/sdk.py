"""``configure()``: attach the toolkit to the TracerProvider that is already installed (ADR-0002).

In AgentCore Runtime, ADOT installs the provider; Strands' telemetry helper may install one too.
``configure()`` never installs a second global provider. It wraps the exporters of the existing
provider's ``BatchSpanProcessor`` / ``SimpleSpanProcessor`` instances, and creates a provider only
when none exists *and* an exporter is passed explicitly.

Call it after the provider and its processors are set up (after ADOT auto-instrumentation or
``StrandsTelemetry().setup_otlp_exporter()``). Processors added later are not wrapped.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from opentelemetry import trace as trace_api
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter

from agentic_observability_aws.core.specs import DEFAULT_MAPPING
from agentic_observability_aws.exporters.reconciling import ReconcilingSpanExporter
from agentic_observability_aws.processors.pipeline import PipelineConfig
from agentic_observability_aws.processors.redactor.redactor import DEFAULT_POLICY, RedactionPolicy


class ConfigurationError(RuntimeError):
    pass


@dataclass
class ConfigureResult:
    provider: str
    created_provider: bool = False
    wrapped: list[str] = field(default_factory=list)
    already_wrapped: list[str] = field(default_factory=list)
    not_wrapped: list[str] = field(default_factory=list)
    """Processors with custom exporters; wrap those in ``ReconcilingSpanExporter`` explicitly."""
    bedrock_hooks: str = "disabled"
    """``installed``, ``already_installed``, ``botocore_not_instrumented``, ``unavailable`` or
    ``disabled`` (see ``integrations.bedrock.hooks.instrument``)."""


def _name(obj: object) -> str:
    return f"{type(obj).__module__}.{type(obj).__qualname__}"


def _processors(provider: TracerProvider) -> tuple[Any, ...]:
    multi = getattr(provider, "_active_span_processor", None)
    return tuple(getattr(multi, "_span_processors", ()))


def _wrap(processor: Any, config: PipelineConfig) -> tuple[str, str] | None:
    """Returns (status, exporter-name), or None when the processor has no reachable exporter."""
    if isinstance(processor, BatchSpanProcessor):
        holder = getattr(processor, "_batch_processor", None)
        attr = "_exporter"
    elif isinstance(processor, SimpleSpanProcessor):
        holder = processor
        attr = "span_exporter"
    else:
        return None
    exporter = getattr(holder, attr, None)
    if holder is None or exporter is None:
        return None
    if isinstance(exporter, ReconcilingSpanExporter):
        return "already", _name(exporter.exporter)
    setattr(holder, attr, ReconcilingSpanExporter(exporter, config))
    return "wrapped", _name(exporter)


def configure(
    *,
    mapping: str = DEFAULT_MAPPING,
    redaction: RedactionPolicy | None = DEFAULT_POLICY,
    enrich_session: bool = True,
    classify_errors: bool = True,
    failure_taxonomy: bool = True,
    cost: bool = True,
    default_region: str | None = None,
    bedrock_hooks: bool = True,
    exporter: SpanExporter | None = None,
    tracer_provider: TracerProvider | None = None,
) -> ConfigureResult:
    """Reconcile, enrich, classify and redact every span the current provider exports.

    ``redaction=None`` disables redaction; the default policy removes content (ADR-0004).
    ``bedrock_hooks`` chains the toolkit's ApplyGuardrail / Retrieve / RetrieveAndGenerate /
    guardrail hooks onto botocore instrumentation, if botocore is already instrumented.
    ``exporter`` adds a ``BatchSpanProcessor`` for it (and creates a provider if none exists).
    """
    config = PipelineConfig(
        mapping=mapping,
        redaction=redaction,
        enrich_session=enrich_session,
        classify_errors=classify_errors,
        failure_taxonomy=failure_taxonomy,
        cost=cost,
        default_region=default_region,
    )
    provider: Any = tracer_provider or trace_api.get_tracer_provider()
    created = False
    if not isinstance(provider, TracerProvider):
        if exporter is None:
            raise ConfigurationError(
                f"no OpenTelemetry SDK TracerProvider is installed ({_name(provider)}); "
                "configure one first (ADOT, StrandsTelemetry) or pass exporter=..."
            )
        provider = TracerProvider()
        trace_api.set_tracer_provider(provider)
        created = True

    result = ConfigureResult(provider=_name(provider), created_provider=created)
    if bedrock_hooks:
        from agentic_observability_aws.integrations.bedrock import hooks

        result.bedrock_hooks = hooks.instrument().status
    for p in _processors(provider):
        outcome = _wrap(p, config)
        if outcome is None:
            result.not_wrapped.append(_name(p))
        elif outcome[0] == "wrapped":
            result.wrapped.append(outcome[1])
        else:
            result.already_wrapped.append(outcome[1])
    if exporter is not None:
        provider.add_span_processor(BatchSpanProcessor(ReconcilingSpanExporter(exporter, config)))
        result.wrapped.append(_name(exporter))
    return result
