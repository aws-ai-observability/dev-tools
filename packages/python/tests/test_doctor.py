"""V-13: read-only doctor checks, with AWS and network calls replaced by fakes."""

from __future__ import annotations

from typing import Any

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import agentic_observability_aws as aoa
from agentic_observability_aws.diagnostics import doctor

SECRET = "not-a-real-secret-value"  # noqa: S105 - fake, asserted absent


class FakeCreds:
    method = "env"
    access_key = "AKIA" + "FAKEFAKEFAKEFAKE"
    secret_key = SECRET


class FakeSession:
    def __init__(
        self, creds: Any = None, region: str | None = "us-east-1", *, empty: bool = False
    ) -> None:
        self.creds = None if empty else (creds or FakeCreds())
        self.region = region

    def get_credentials(self) -> Any:
        return self.creds

    def get_config_variable(self, name: str) -> Any:
        return self.region if name == "region" else None


def by_name(checks: list[doctor.Check]) -> dict[str, doctor.Check]:
    return {c.name: c for c in checks}


def test_provider_wrapped_and_unwrapped() -> None:
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(InMemorySpanExporter()))
    before = by_name(doctor.check_provider({}, provider))
    assert before["toolkit attached"].status == doctor.WARN
    aoa.configure(tracer_provider=provider)
    after = by_name(doctor.check_provider({}, provider))
    assert after["toolkit attached"].status == doctor.OK
    assert after["tracer provider"].data["processors"][0]["reconciled"] is True


@pytest.mark.parametrize(
    ("env", "name", "status"),
    [
        (
            {
                "OTEL_EXPORTER_OTLP_ENDPOINT": "https://xray.us-east-1.amazonaws.com",
                "OTEL_EXPORTER_OTLP_PROTOCOL": "grpc",
            },
            "exporter protocol",
            doctor.FAIL,
        ),
        (
            {"OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "https://xray.us-east-1.amazonaws.com/v1/spans"},
            "exporter path",
            doctor.WARN,
        ),
        ({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://localhost:4318"}, "exporter endpoint", doctor.OK),
        ({}, "exporter endpoint", doctor.INFO),
    ],
)
def test_exporter_checks(env: dict[str, str], name: str, status: str) -> None:
    assert by_name(doctor.check_exporter(env))[name].status == status


def test_content_capture_and_adot_redaction() -> None:
    checks = by_name(
        doctor.check_content_capture(
            {"TRACELOOP_TRACE_CONTENT": "true", "AWS_REDACT_SPAN_ATTRIBUTES": "gen_ai.*"}
        )
    )
    assert checks["content capture flags"].status == doctor.WARN
    assert checks["ADOT attribute redaction"].status == doctor.OK


def test_credentials_report_method_never_values() -> None:
    checks = doctor.check_credentials({}, lambda _env: FakeSession())
    assert by_name(checks)["AWS credentials"].detail == "resolved via env"
    assert SECRET not in repr([c.to_dict() for c in checks])
    assert "FAKEFAKE" not in repr([c.to_dict() for c in checks])
    missing = by_name(
        doctor.check_credentials({}, lambda _env: FakeSession(region=None, empty=True))
    )
    assert missing["AWS credentials"].status == doctor.FAIL
    assert missing["AWS region"].status == doctor.WARN


def _omni(transaction: Any, probe_error: Exception | None = None) -> dict[str, doctor.Check]:
    def probe(host: str) -> None:
        assert host == "xray.us-east-1.amazonaws.com"
        if probe_error:
            raise probe_error

    def ts(_session: Any, region: str) -> dict[str, Any]:
        if isinstance(transaction, Exception):
            raise transaction
        return dict(transaction)

    return by_name(
        doctor.check_omni(
            {"AWS_REGION": "us-east-1"},
            session_factory=lambda _env: FakeSession(),
            probe=probe,
            transaction_search=ts,
        )
    )


def test_omni_all_good() -> None:
    checks = _omni({"Destination": "CloudWatchLogs", "Status": "ACTIVE"})
    assert checks["endpoint reachability"].status == doctor.OK
    assert checks["Transaction Search"].status == doctor.OK


def test_omni_transaction_search_off_and_unreachable() -> None:
    checks = _omni({"Destination": "XRay", "Status": "ACTIVE"}, probe_error=OSError("refused"))
    assert checks["Transaction Search"].status == doctor.FAIL
    assert checks["endpoint reachability"].status == doctor.FAIL
    assert doctor.worst(list(checks.values())) == doctor.FAIL


def test_omni_api_error_is_a_warning() -> None:
    assert _omni(RuntimeError("AccessDenied"))["Transaction Search"].status == doctor.WARN


def test_omni_offline_makes_no_calls() -> None:
    def fail(*_: Any) -> Any:
        raise AssertionError("network call in offline mode")

    checks = by_name(
        doctor.check_omni(
            {"AWS_REGION": "eu-west-1"},
            offline=True,
            session_factory=lambda _env: FakeSession(),
            probe=fail,
            transaction_search=fail,
        )
    )
    assert checks["Transaction Search"].status == doctor.SKIP
    assert "xray.eu-west-1.amazonaws.com" in checks["CloudWatch OTLP traces endpoint"].detail
