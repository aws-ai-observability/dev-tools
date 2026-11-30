"""Send OTLP/JSON trace requests to an OTLP/HTTP endpoint (backlog E-05).

Used by ``telemetry send`` to replay captured or normalized traces into a Collector or a backend,
for example to smoke-test a deployment from ``collector/config``. Standard library only.
"""

from __future__ import annotations

import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from agentic_observability_aws.core import otlp_json
from agentic_observability_aws.core.model import TraceBatch

TRACES_PATH = "/v1/traces"


class SendError(RuntimeError):
    pass


@dataclass(frozen=True)
class SendResult:
    endpoint: str
    status: int
    spans: int
    body: str = ""


def traces_url(endpoint: str) -> str:
    """``http://host:4318`` → ``http://host:4318/v1/traces``; a URL ending in it is kept."""
    if not endpoint.startswith(("http://", "https://")):
        raise SendError(f"endpoint must be an http:// or https:// URL: {endpoint!r}")
    url = endpoint.rstrip("/")
    return url if url.endswith(TRACES_PATH) else url + TRACES_PATH


def retime(batch: TraceBatch, now_ns: int | None = None) -> int:
    """Shift every timestamp so the latest span ends at ``now_ns``. Returns the shift applied.

    Backends index by time: Jaeger and Tempo search recent windows, and CloudWatch rejects spans
    outside its timestamp window (see the ``omni`` profile).
    """
    spans = list(batch.spans())
    latest = max((s.end_time_unix_nano for s in spans), default=0)
    if not latest:
        return 0
    shift = (now_ns if now_ns is not None else time.time_ns()) - latest
    for s in spans:
        if s.start_time_unix_nano:
            s.start_time_unix_nano += shift
        if s.end_time_unix_nano:
            s.end_time_unix_nano += shift
        for e in s.events:
            if e.time_unix_nano:
                e.time_unix_nano += shift
    return shift


def send(
    batch: TraceBatch,
    endpoint: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> SendResult:
    url = traces_url(endpoint)
    request = urllib.request.Request(  # noqa: S310 - scheme checked in traces_url
        url,
        data=otlp_json.dumps(batch, indent=None).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return SendResult(url, response.status, len(batch), response.read(2048).decode())
    except urllib.error.HTTPError as e:
        body = e.read(2048).decode(errors="replace")
        raise SendError(f"{url}: HTTP {e.code}: {body.strip()[:500]}") from e
    except OSError as e:
        raise SendError(f"{url}: {e}") from e
