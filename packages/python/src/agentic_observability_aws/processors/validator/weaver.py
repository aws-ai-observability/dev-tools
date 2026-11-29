"""Weaver live-check bridge for per-span conformance (backlog V-07, ADR-0007).

Starts ``weaver registry live-check`` (a ``weaver`` binary on PATH, or the ``otel/weaver`` Docker
image), replays the batch to its gRPC OTLP listener, reads the report from its admin API
(``--output http``) and converts Weaver's advice into findings with ``source="weaver"``.

Weaver v0.28.0 listens for OTLP over gRPC only, so replay needs the ``conformance`` extra
(``opentelemetry-exporter-otlp-proto-grpc``). The GenAI registry is a v2 registry that depends
on core semconv; ``--v2 --search-all-attributes`` makes Weaver resolve core attributes too.

Weaver's report embeds attribute values. They are not copied into findings.
"""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from agentic_observability_aws.core.findings import Finding, Severity
from agentic_observability_aws.core.model import TraceBatch
from agentic_observability_aws.core.sdk_bridge import to_readable
from agentic_observability_aws.core.specs import specifications_dir

CHECK = "conformance"
SOURCE = "weaver"
LEVELS = {
    "violation": Severity.ERROR,
    "improvement": Severity.WARNING,
    "information": Severity.INFO,
}
# Every GenAI attribute is at "development" stability in v0.1.0, so not_stable is pure noise.
DEFAULT_EXCLUDE = ("not_stable",)
_DROPPED_CONTEXT_KEYS = frozenset({"attribute_value", "value"})


class WeaverUnavailable(RuntimeError):
    """Weaver cannot be run here (no binary, no Docker, or no gRPC exporter installed)."""


def _target() -> dict[str, Any]:
    data = yaml.safe_load(
        (specifications_dir() / "semantic-conventions" / "target.yaml").read_text()
    )
    return data if isinstance(data, dict) else {}


def default_registry() -> str:
    genai = _target()["genai"]
    return f"{genai['repository']}.git@{genai['version']}[model]"


def default_image() -> str:
    version = _target().get("validation_tool", {}).get("version", "v0.28.0")
    return f"otel/weaver:{version}"


@dataclass
class WeaverOptions:
    binary: str | None = None
    """Path to a ``weaver`` binary. ``None``: use ``weaver`` from PATH, else Docker."""
    image: str | None = None
    registry: str | None = None
    startup_timeout: float = 180.0
    exclude: tuple[str, ...] = DEFAULT_EXCLUDE
    extra_args: list[str] = field(default_factory=list)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http(method: str, url: str, timeout: float = 60.0) -> tuple[int, bytes]:
    req = urllib.request.Request(url, method=method)  # noqa: S310 - fixed http://127.0.0.1 URL
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as e:
        return int(e.code), e.read()


def _command(opts: WeaverOptions, grpc: int, admin: int) -> tuple[list[str], str | None]:
    live_check = [
        "registry", "live-check",
        "-r", opts.registry or default_registry(),
        "--v2", "--search-all-attributes",
        "--input-source", "otlp",
        "--format", "json", "--output", "http",
        *opts.extra_args,
    ]  # fmt: skip
    binary = opts.binary or shutil.which("weaver")
    if binary:
        return [
            binary, *live_check,
            "--otlp-grpc-address", "127.0.0.1",
            "--otlp-grpc-port", str(grpc), "--admin-port", str(admin),
        ], None  # fmt: skip
    docker = shutil.which("docker")
    if not docker:
        raise WeaverUnavailable(
            "Weaver not found: install the weaver binary "
            "(https://github.com/open-telemetry/weaver) or Docker"
        )
    name = f"aoa-weaver-{uuid.uuid4().hex[:12]}"
    return [
        docker, "run", "--rm", "--name", name,
        "-p", f"127.0.0.1:{grpc}:4317", "-p", f"127.0.0.1:{admin}:4320",
        opts.image or default_image(), *live_check,
        "--otlp-grpc-address", "0.0.0.0",  # noqa: S104 - inside the container only
        "--otlp-grpc-port", "4317", "--admin-port", "4320",
    ], name  # fmt: skip


def _replay(batch: TraceBatch, grpc: int) -> None:
    try:
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import SpanExportResult
    except ImportError as e:
        raise WeaverUnavailable(
            "conformance replay needs the gRPC exporter: "
            "pip install 'agentic-observability-aws[conformance]'"
        ) from e
    resources: dict[int, Any] = {}
    scopes: dict[int, Any] = {}
    spans = [to_readable(s, None, resources, scopes) for s in batch.spans()]
    exporter = OTLPSpanExporter(endpoint=f"127.0.0.1:{grpc}", insecure=True, timeout=30)
    try:
        if exporter.export(spans) is not SpanExportResult.SUCCESS:
            raise RuntimeError("Weaver did not accept the replayed spans")
    finally:
        exporter.shutdown()


def run_report(batch: TraceBatch, opts: WeaverOptions | None = None) -> dict[str, Any]:
    """Run live-check on ``batch`` and return Weaver's raw JSON report."""
    opts = opts or WeaverOptions()
    grpc, admin = _free_port(), _free_port()
    cmd, container = _command(opts, grpc, admin)
    base = f"http://127.0.0.1:{admin}"
    with tempfile.TemporaryFile() as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)  # noqa: S603
        try:
            deadline = time.monotonic() + opts.startup_timeout
            while True:
                if proc.poll() is not None:
                    log.seek(0)
                    tail = log.read().decode(errors="replace")[-2000:]
                    raise RuntimeError(f"Weaver exited with code {proc.returncode}:\n{tail}")
                try:
                    if _http("GET", f"{base}/health", timeout=2)[0] == 200:
                        break
                except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
                    pass
                if time.monotonic() > deadline:
                    raise RuntimeError(f"Weaver did not start within {opts.startup_timeout:.0f}s")
                time.sleep(0.5)
            _replay(batch, grpc)
            _http("POST", f"{base}/stop", timeout=120)
            status, body = _http("GET", f"{base}/report", timeout=120)
            if status != 200:
                raise RuntimeError(f"Weaver /report returned HTTP {status}")
            report: dict[str, Any] = json.loads(body)
            _http("POST", f"{base}/shutdown", timeout=10)
            return report
        finally:
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
            if container and shutil.which("docker"):
                subprocess.run(  # noqa: S603
                    [str(shutil.which("docker")), "rm", "-f", container],
                    capture_output=True,
                    check=False,
                )


def _walk(
    node: Any,
    span: tuple[str, str, str],
    where: str,
    exclude: frozenset[str],
    out: dict[tuple[str, ...], Finding],
) -> None:
    if isinstance(node, list):
        for item in node:
            _walk(item, span, where, exclude, out)
        return
    if not isinstance(node, dict):
        return
    for advice in (node.get("live_check_result") or {}).get("all_advice") or []:
        code = str(advice.get("id", "unknown"))
        if code in exclude:
            continue
        context = {
            k: v for k, v in (advice.get("context") or {}).items() if k not in _DROPPED_CONTEXT_KEYS
        }
        if where:
            context["location"] = where
        message = str(advice.get("message", ""))
        key = (code, span[0], span[1], where, message)
        if key not in out:
            out[key] = Finding(
                code=code,
                severity=LEVELS.get(str(advice.get("level")), Severity.INFO),
                message=message,
                check=CHECK,
                source=SOURCE,
                trace_id=span[0],
                span_id=span[1],
                span_name=span[2],
                context=context,
            )
    for key, child in node.items():
        if key == "live_check_result" or not isinstance(child, (dict, list)):
            continue
        if key in ("attributes", "span_events") and isinstance(child, list):
            for item in child:
                name = item.get("name", "") if isinstance(item, dict) else ""
                if key == "span_events":
                    item_where = f"event {name}"
                else:
                    item_where = f"{where} / {name}" if where else str(name)
                _walk(item, span, item_where, exclude, out)
        else:
            _walk(child, span, "link" if key == "span_links" else where, exclude, out)


def parse_report(
    report: dict[str, Any], exclude: tuple[str, ...] = DEFAULT_EXCLUDE
) -> list[Finding]:
    out: dict[tuple[str, ...], Finding] = {}
    excluded = frozenset(exclude)
    for sample in report.get("samples") or []:
        if not isinstance(sample, dict):
            continue
        for kind, body in sample.items():
            if not isinstance(body, dict):
                continue
            if kind == "span":
                ctx = (
                    str(body.get("trace_id", "")),
                    str(body.get("span_id", "")),
                    str(body.get("name", "")),
                )
            else:
                ctx = ("", "", kind)
            _walk(body, ctx, "", excluded, out)
    return list(out.values())


def run(batch: TraceBatch, opts: WeaverOptions | None = None) -> list[Finding]:
    opts = opts or WeaverOptions()
    return parse_report(run_report(batch, opts), opts.exclude)


def save_report(report: dict[str, Any], path: Path) -> None:
    """Write Weaver's raw report. It contains attribute values: treat it as sensitive."""
    path.write_text(json.dumps(report, indent=2))
