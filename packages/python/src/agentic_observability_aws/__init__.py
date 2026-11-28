"""agentic-observability-aws: AWS-first, OpenTelemetry-native toolkit for agentic AI telemetry.

v0.1 public API:

* :func:`configure` attaches reconciliation, ``session.id`` enrichment and fail-closed redaction
  to the TracerProvider that is already installed (ADOT, Strands, or your own).
* :class:`ReconcilingSpanExporter` wraps one exporter explicitly.
* :class:`Pipeline` and :func:`validate` work on OTLP/JSON loaded with :func:`load_otlp_json`.
"""

from importlib.metadata import PackageNotFoundError, version

from agentic_observability_aws.core.findings import Finding, Severity
from agentic_observability_aws.core.otlp_json import dumps as dump_otlp_json
from agentic_observability_aws.core.otlp_json import load as load_otlp_json
from agentic_observability_aws.exporters.reconciling import ReconcilingSpanExporter
from agentic_observability_aws.processors.pipeline import Pipeline, PipelineConfig
from agentic_observability_aws.processors.redactor.redactor import RedactionPolicy
from agentic_observability_aws.processors.validator.runner import ValidationOptions, validate
from agentic_observability_aws.sdk import ConfigurationError, ConfigureResult, configure

try:
    __version__ = version("agentic-observability-aws")
except PackageNotFoundError:  # pragma: no cover - running from a source tree without install
    __version__ = "0.0.0"

__all__ = [
    "ConfigurationError",
    "ConfigureResult",
    "Finding",
    "Pipeline",
    "PipelineConfig",
    "ReconcilingSpanExporter",
    "RedactionPolicy",
    "Severity",
    "ValidationOptions",
    "__version__",
    "configure",
    "dump_otlp_json",
    "load_otlp_json",
    "validate",
]
