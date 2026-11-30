"""OTLP/HTTP span exporter for the CloudWatch traces endpoint (backlog E-01, ADR-0005).

``cloudwatch_span_exporter()`` returns an ``OTLPSpanExporter`` for
``https://xray.<region>.amazonaws.com/v1/traces`` that authenticates each request with either:

* **SigV4** (default): credentials from the botocore chain (environment, shared config, container
  or instance role), service ``xray``. Credentials are read per request, so rotated role
  credentials are picked up. Only ``Content-Type`` and ``Host`` are signed, as in ADOT's
  ``AwsAuthSession``: urllib3 may rewrite other headers after signing.
* **API key**: a CloudWatch API key sent as a bearer token (``api_key=``).

Pass the exporter to ``configure(exporter=...)`` so spans are reconciled and redacted before they
are sent. Telemetry sent here appears in CloudWatch Omni and Application Signals.

Requires the ``cloudwatch`` extra (botocore, opentelemetry-exporter-otlp-proto-http).
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

SERVICE = "xray"
EXTRA_HINT = "install the extra: pip install 'agentic-observability-aws[cloudwatch]'"


class CloudWatchExportError(RuntimeError):
    pass


def traces_endpoint(region: str) -> str:
    """The CloudWatch (X-Ray) OTLP traces endpoint of ``region``."""
    suffix = "amazonaws.com.cn" if region.startswith("cn-") else "amazonaws.com"
    return f"https://xray.{region}.{suffix}/v1/traces"


def _region(region: str | None, botocore_session: Any) -> str:
    found = (
        region
        or os.environ.get("AWS_REGION")
        or os.environ.get("AWS_DEFAULT_REGION")
        or (botocore_session.get_config_variable("region") if botocore_session else None)
    )
    if not found:
        raise CloudWatchExportError(
            "no AWS Region: pass region=..., or set AWS_REGION or AWS_DEFAULT_REGION"
        )
    return str(found)


try:
    import requests

    _SessionBase: type[Any] = requests.Session
except ImportError:  # pragma: no cover - requests comes with the OTLP/HTTP exporter
    _SessionBase = object


class SigV4Session(_SessionBase):  # type: ignore[misc]
    """A ``requests.Session`` that signs every request with SigV4."""

    def __init__(self, region: str, service: str = SERVICE, botocore_session: Any = None) -> None:
        if _SessionBase is object:
            raise CloudWatchExportError(EXTRA_HINT)
        super().__init__()
        try:
            from botocore.session import Session as BotocoreSession
        except ImportError as e:
            raise CloudWatchExportError(EXTRA_HINT) from e
        self.region = region
        self.service = service
        self._botocore = botocore_session or BotocoreSession()

    def send(self, request: Any, **kwargs: Any) -> Any:
        from botocore.auth import SigV4Auth
        from botocore.awsrequest import AWSRequest

        credentials = self._botocore.get_credentials()
        if credentials is None:
            raise CloudWatchExportError(
                "no AWS credentials found for SigV4 signing (botocore credential chain)"
            )
        signed = AWSRequest(
            method=request.method,
            url=request.url,
            headers={"Content-Type": request.headers.get("Content-Type", "application/x-protobuf")},
            data=request.body or b"",
        )
        SigV4Auth(credentials.get_frozen_credentials(), self.service, self.region).add_auth(signed)
        request.headers.update(dict(signed.headers))
        return super().send(request, **kwargs)


def cloudwatch_span_exporter(
    region: str | None = None,
    *,
    api_key: str | None = None,
    botocore_session: Any = None,
    endpoint: str | None = None,
    compression: str = "gzip",
    timeout: float = 10.0,
) -> OTLPSpanExporter:
    """An OTLP/HTTP span exporter for the CloudWatch traces endpoint.

    ``api_key`` switches from SigV4 to bearer-token authentication (a CloudWatch API key).
    ``endpoint`` overrides the endpoint derived from the Region (VPC endpoints, testing).
    """
    try:
        from opentelemetry.exporter.otlp.proto.http import Compression
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    except ImportError as e:
        raise CloudWatchExportError(EXTRA_HINT) from e

    resolved = _region(region, botocore_session)
    headers: dict[str, str] = {}
    session: Any
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
        if _SessionBase is object:  # pragma: no cover
            raise CloudWatchExportError(EXTRA_HINT)
        session = _SessionBase()
    else:
        session = SigV4Session(resolved, SERVICE, botocore_session)
    return OTLPSpanExporter(
        endpoint=endpoint or traces_endpoint(resolved),
        headers=headers,
        timeout=timeout,
        compression=Compression(compression),
        session=session,
    )
