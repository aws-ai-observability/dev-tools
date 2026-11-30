"""``telemetry send`` (backlog E-05) against a local HTTP listener."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
from conftest import FIXTURES, load
from typer.testing import CliRunner

from agentic_observability_aws.cli.main import app
from agentic_observability_aws.core import otlp_json
from agentic_observability_aws.exporters import otlp_http

runner = CliRunner()
FIXTURE = FIXTURES / "strands/1.68.0/default/single_agent_tool.json"


class Listener:
    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, str], bytes]] = []
        self.status = 200
        self.url = ""


@pytest.fixture
def listener() -> Iterator[Listener]:
    box = Listener()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            box.requests.append((self.path, dict(self.headers), body))
            self.send_response(box.status)
            self.end_headers()
            self.wfile.write(b"{}" if box.status == 200 else b"rejected")

        def log_message(self, *args: Any) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    box.url = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield box
    server.shutdown()


def test_traces_url() -> None:
    assert otlp_http.traces_url("http://c:4318") == "http://c:4318/v1/traces"
    assert otlp_http.traces_url("http://c:4318/") == "http://c:4318/v1/traces"
    assert otlp_http.traces_url("https://x/api/public/otel/v1/traces").endswith("otel/v1/traces")
    with pytest.raises(otlp_http.SendError):
        otlp_http.traces_url("c:4318")


def test_send_normalizes_and_redacts_by_default(listener: Listener) -> None:
    result = runner.invoke(
        app, ["telemetry", "send", "--endpoint", listener.url, "-H", "X-Tenant=a=b", str(FIXTURE)]
    )
    assert result.exit_code == 0, result.output
    ((path, headers, body),) = listener.requests
    assert path == "/v1/traces"
    assert headers["Content-Type"] == "application/json"
    assert headers["X-Tenant"] == "a=b"
    sent = otlp_json.loads(body)
    assert len(sent) == len(load("strands/1.68.0/default/single_agent_tool.json"))
    for s in sent.spans():
        assert "gen_ai.system" not in s.attributes
        assert not [e for e in s.events if e.name.endswith(".message")]


def test_send_raw_is_unchanged(listener: Listener) -> None:
    result = runner.invoke(
        app, ["telemetry", "send", "--raw", "--endpoint", listener.url, str(FIXTURE)]
    )
    assert result.exit_code == 0, result.output
    assert "unchanged" in result.output
    sent = otlp_json.loads(listener.requests[0][2])
    original = load("strands/1.68.0/default/single_agent_tool.json")
    assert otlp_json.to_dict(sent) == otlp_json.to_dict(original)


def test_retime_moves_the_latest_end_to_now() -> None:
    batch = load("strands/1.68.0/default/single_agent_tool.json")
    before = {s.span_id: (s.start_time_unix_nano, s.end_time_unix_nano) for s in batch.spans()}
    shift = otlp_http.retime(batch, now_ns=2_000_000_000_000_000_000)
    assert max(s.end_time_unix_nano for s in batch.spans()) == 2_000_000_000_000_000_000
    for s in batch.spans():
        start, end = before[s.span_id]
        assert (s.start_time_unix_nano, s.end_time_unix_nano) == (start + shift, end + shift)


def test_http_errors_exit_1(listener: Listener) -> None:
    listener.status = 400
    result = runner.invoke(app, ["telemetry", "send", "--endpoint", listener.url, str(FIXTURE)])
    assert result.exit_code == 1
    assert "HTTP 400" in result.output
    assert "rejected" in result.output


def test_bad_header_and_endpoint_exit_2() -> None:
    assert runner.invoke(app, ["telemetry", "send", "-H", "novalue", str(FIXTURE)]).exit_code == 2
    result = runner.invoke(app, ["telemetry", "send", "--endpoint", "localhost", str(FIXTURE)])
    assert result.exit_code == 2


def test_unreachable_endpoint_exit_1() -> None:
    result = runner.invoke(
        app,
        ["telemetry", "send", "--endpoint", "http://127.0.0.1:9", "--timeout", "1", str(FIXTURE)],
    )
    assert result.exit_code == 1
    assert "error:" in result.output
