"""agentic-observability-aws: AWS-first, OpenTelemetry-native toolkit for agentic AI telemetry.

Public API:

* :func:`configure` attaches reconciliation, ``session.id`` enrichment, error classification,
  failure diagnosis, cost estimates and fail-closed redaction to the TracerProvider that is
  already installed (ADOT, Strands, or your own), and adds the Bedrock hooks to botocore
  instrumentation (:func:`instrument_bedrock`).
* :func:`compare_experiment` compares completed request traces across explicit chaos windows;
  :func:`annotate_experiment` adds experiment metadata only when called explicitly.
* :class:`ReconcilingSpanExporter` wraps one exporter explicitly.
* :class:`Pipeline` and :func:`validate` work on OTLP/JSON loaded with :func:`load_otlp_json`;
  pass a :class:`Report` to collect changes, diagnoses and per-trace cost totals.
"""

from importlib.metadata import PackageNotFoundError, version

from agentic_observability_aws.core.findings import Finding, Severity
from agentic_observability_aws.core.otlp_json import dumps as dump_otlp_json
from agentic_observability_aws.core.otlp_json import load as load_otlp_json
from agentic_observability_aws.exporters.reconciling import ReconcilingSpanExporter
from agentic_observability_aws.integrations.bedrock.hooks import instrument as instrument_bedrock
from agentic_observability_aws.observability.behavior import (
    BehaviorOptions,
    analyze_behavior,
    annotate_behavior,
)
from agentic_observability_aws.observability.profiling import profile_trace
from agentic_observability_aws.observability.topology import reconstruct_trace
from agentic_observability_aws.processors.normalizer.engine import Report
from agentic_observability_aws.processors.pipeline import Pipeline, PipelineConfig
from agentic_observability_aws.processors.redactor.redactor import RedactionPolicy
from agentic_observability_aws.processors.validator.runner import ValidationOptions, validate
from agentic_observability_aws.reliability.resilience import (
    Experiment,
    ResilienceOptions,
    Window,
    annotate_experiment,
    compare_experiment,
)
from agentic_observability_aws.reliability.slo import (
    ReliabilityConfig,
    application_signals_slo,
    emit_sli_counters,
    evaluate_gate,
    sli_counters,
)
from agentic_observability_aws.sdk import ConfigurationError, ConfigureResult, configure

try:
    __version__ = version("agentic-observability-aws")
except PackageNotFoundError:  # pragma: no cover - running from a source tree without install
    __version__ = "0.0.0"

__all__ = [
    "BehaviorOptions",
    "ConfigurationError",
    "ConfigureResult",
    "Experiment",
    "Finding",
    "Pipeline",
    "PipelineConfig",
    "ReconcilingSpanExporter",
    "RedactionPolicy",
    "ReliabilityConfig",
    "Report",
    "ResilienceOptions",
    "Severity",
    "ValidationOptions",
    "Window",
    "__version__",
    "analyze_behavior",
    "annotate_behavior",
    "annotate_experiment",
    "application_signals_slo",
    "compare_experiment",
    "configure",
    "dump_otlp_json",
    "emit_sli_counters",
    "evaluate_gate",
    "instrument_bedrock",
    "load_otlp_json",
    "profile_trace",
    "reconstruct_trace",
    "sli_counters",
    "validate",
]
