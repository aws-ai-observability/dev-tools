"""agentic-observability-aws: AWS-first, OpenTelemetry-native toolkit for agentic AI telemetry.

Release line 0.0.x. The public API arrives with v0.1 (see ROADMAP.md).
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("agentic-observability-aws")
except PackageNotFoundError:  # pragma: no cover - running from a source tree without install
    __version__ = "0.0.0"

__all__ = ["__version__"]
