"""In-process export to the CloudWatch OTLP endpoints, without a Collector (backlog E-01)."""

from agentic_observability_aws.integrations.cloudwatch.exporter import (
    CloudWatchExportError,
    SigV4Session,
    cloudwatch_span_exporter,
    traces_endpoint,
)

__all__ = ["CloudWatchExportError", "SigV4Session", "cloudwatch_span_exporter", "traces_endpoint"]
