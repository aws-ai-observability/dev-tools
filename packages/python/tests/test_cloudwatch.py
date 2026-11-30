"""In-process CloudWatch OTLP exporter (backlog E-01). Requests are signed, never sent."""

from __future__ import annotations

from typing import Any

import pytest
import requests
from botocore.credentials import Credentials
from botocore.session import Session as BotocoreSession
from opentelemetry.sdk.trace import TracerProvider

from agentic_observability_aws.integrations.cloudwatch import (
    CloudWatchExportError,
    SigV4Session,
    cloudwatch_span_exporter,
    traces_endpoint,
)
from agentic_observability_aws.sdk import configure


class Sent:
    def __init__(self) -> None:
        self.requests: list[requests.PreparedRequest] = []


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> Sent:
    box = Sent()

    def fake_send(self: requests.Session, request: requests.PreparedRequest, **_: Any) -> Any:
        box.requests.append(request)
        r = requests.Response()
        r.status_code = 200
        r._content = b""
        return r

    monkeypatch.setattr(requests.Session, "send", fake_send)
    return box


def _botocore(region: str = "us-west-2") -> BotocoreSession:
    s = BotocoreSession()
    s.set_credentials("AKIDEXAMPLE", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY", "token")
    s.set_config_variable("region", region)
    return s


def _export_one(exporter: Any) -> None:
    provider = TracerProvider()
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor

    provider.add_span_processor(SimpleSpanProcessor(exporter))
    with provider.get_tracer("t").start_as_current_span("invoke_agent support") as span:
        span.set_attribute("gen_ai.operation.name", "invoke_agent")
    provider.shutdown()


def test_endpoint_by_partition() -> None:
    assert traces_endpoint("us-east-1") == "https://xray.us-east-1.amazonaws.com/v1/traces"
    assert traces_endpoint("cn-north-1") == "https://xray.cn-north-1.amazonaws.com.cn/v1/traces"


def test_sigv4_signs_for_xray(sent: Sent) -> None:
    _export_one(cloudwatch_span_exporter(botocore_session=_botocore()))
    (req,) = sent.requests
    assert req.url == "https://xray.us-west-2.amazonaws.com/v1/traces"
    auth = req.headers["Authorization"]
    assert auth.startswith("AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/")
    assert "/us-west-2/xray/aws4_request" in auth
    assert "SignedHeaders=content-type;host;x-amz-date;x-amz-security-token" in auth
    assert req.headers["X-Amz-Security-Token"] == "token"
    assert req.headers["Content-Encoding"] == "gzip"
    assert req.headers["Content-Type"] == "application/x-protobuf"


def test_credentials_are_read_per_request(sent: Sent) -> None:
    bc = _botocore()
    exporter = cloudwatch_span_exporter(botocore_session=bc)
    _export_one(exporter)
    bc._credentials = Credentials("AKIDROTATED", "x" * 40, None)
    _export_one(cloudwatch_span_exporter(botocore_session=bc))
    assert "AKIDROTATED/" in sent.requests[-1].headers["Authorization"]


def test_api_key_uses_bearer_and_no_sigv4(sent: Sent) -> None:
    _export_one(cloudwatch_span_exporter("eu-west-1", api_key="cw-key"))
    (req,) = sent.requests
    assert req.headers["Authorization"] == "Bearer cw-key"
    assert "X-Amz-Date" not in req.headers
    assert req.url == "https://xray.eu-west-1.amazonaws.com/v1/traces"


def test_region_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("AWS_DEFAULT_REGION", raising=False)
    monkeypatch.setenv("AWS_CONFIG_FILE", "/nonexistent")
    with pytest.raises(CloudWatchExportError, match="no AWS Region"):
        cloudwatch_span_exporter(botocore_session=BotocoreSession())
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")
    exporter = cloudwatch_span_exporter(api_key="k")
    assert exporter._endpoint == "https://xray.ap-south-1.amazonaws.com/v1/traces"


def test_missing_credentials_fail_the_export(sent: Sent, monkeypatch: pytest.MonkeyPatch) -> None:
    session = SigV4Session("us-east-1", botocore_session=_botocore())
    monkeypatch.setattr(session._botocore, "get_credentials", lambda: None)
    req = requests.Request("POST", "https://xray.us-east-1.amazonaws.com/v1/traces", data=b"x")
    with pytest.raises(CloudWatchExportError, match="no AWS credentials"):
        session.send(req.prepare())


def test_configure_reconciles_before_cloudwatch(sent: Sent) -> None:
    provider = TracerProvider()
    result = configure(
        exporter=cloudwatch_span_exporter(botocore_session=_botocore()),
        tracer_provider=provider,
        bedrock_hooks=False,
    )
    assert result.wrapped == [
        "opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter"
    ]
    with provider.get_tracer("strands.telemetry.tracer", "1.68.0").start_as_current_span(
        "chat"
    ) as span:
        span.set_attribute("gen_ai.operation.name", "chat")
        span.set_attribute("gen_ai.input.messages", "secret prompt")
    provider.shutdown()
    (req,) = sent.requests
    import gzip

    assert b"secret prompt" not in gzip.decompress(req.body)
