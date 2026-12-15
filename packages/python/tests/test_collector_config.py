"""Collector config generator (E-02) and Collector-mode content redaction (E-03)."""

from __future__ import annotations

import fnmatch
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import FIXTURES, REPO, docker_available
from typer.testing import CliRunner

from agentic_observability_aws.cli.main import app
from agentic_observability_aws.core import otlp_json
from agentic_observability_aws.integrations.collector import config, redaction
from agentic_observability_aws.processors.pipeline import Pipeline, PipelineConfig
from agentic_observability_aws.processors.redactor.redactor import (
    DEFAULT_POLICY,
    RedactionPolicy,
)

CONFIG_DIR = REPO / "collector" / "config"
CHECKED_IN = [
    *sorted(CONFIG_DIR.glob("*.yaml")),
    REPO / "examples" / "collector-routing" / "tempo-jaeger.yaml",
]
COLLECTOR_IMAGE = os.environ.get(
    "AOA_COLLECTOR_IMAGE", "otel/opentelemetry-collector-contrib:0.166.0"
)
JAEGER_IMAGE = "cr.jaegertracing.io/jaegertracing/jaeger:2.23.0"
runner = CliRunner()


def _parse(spec: config.ConfigSpec) -> dict[str, Any]:
    return yaml.safe_load(config.render(spec))  # type: ignore[no-any-return]


def _components(cfg: dict[str, Any], kind: str) -> set[str]:
    return set(cfg.get(kind) or {})


# -- generator ------------------------------------------------------------------------------------


@pytest.mark.parametrize("backend", sorted(config.BACKENDS))
def test_every_backend_renders_a_consistent_config(backend: str) -> None:
    cfg = _parse(config.ConfigSpec((backend,)))
    exporters = _components(cfg, "exporters")
    connectors = _components(cfg, "connectors")
    processors = _components(cfg, "processors")
    for name, pipeline in cfg["service"]["pipelines"].items():
        for r in pipeline["receivers"]:
            assert r in _components(cfg, "receivers") | connectors, (name, r)
        for p in pipeline["processors"]:
            assert p in processors, (name, p)
        for e in pipeline["exporters"]:
            assert e in exporters | connectors, (name, e)
    assert set(cfg["service"].get("extensions", [])) == _components(cfg, "extensions")
    traces = cfg["service"]["pipelines"]["traces"]
    assert traces["processors"] == [
        "memory_limiter",
        "transform/genai",
        "filter/content_events",
        "transform/redact",
        "batch",
    ]


def test_fan_out_to_several_backends() -> None:
    cfg = _parse(config.ConfigSpec(("cloudwatch", "langfuse", "datadog", "tempo", "jaeger")))
    assert cfg["service"]["pipelines"]["traces"]["exporters"] == [
        "otlphttp/cloudwatch_traces",
        "otlphttp/langfuse",
        "datadog/connector",
        "datadog",
        "otlp/tempo",
        "otlp/jaeger",
    ]
    assert set(cfg["service"]["pipelines"]) == {"traces", "logs/cloudwatch", "metrics/datadog"}


def test_cloudwatch_endpoints_and_sigv4() -> None:
    cfg = _parse(config.ConfigSpec(("cloudwatch",)))
    traces = cfg["exporters"]["otlphttp/cloudwatch_traces"]
    assert traces["traces_endpoint"] == "https://xray.${env:AWS_REGION}.amazonaws.com/v1/traces"
    assert traces["headers"] == {
        "x-aws-log-group": "${env:AGENTIC_OBSERVABILITY_AWS_LOG_GROUP}",
        "x-aws-log-stream": "default",
    }
    assert cfg["extensions"]["sigv4auth/xray"] == {"region": "${env:AWS_REGION}", "service": "xray"}
    assert cfg["exporters"]["otlphttp/cloudwatch_logs"]["auth"] == {
        "authenticator": "sigv4auth/logs"
    }


def test_keep_content_leaves_out_redaction() -> None:
    spec = config.ConfigSpec(("langfuse",), redact_content=False)
    text = config.render(spec)
    cfg = yaml.safe_load(text)
    assert "transform/redact" not in cfg["processors"]
    assert cfg["service"]["pipelines"]["traces"]["processors"] == [
        "memory_limiter",
        "transform/genai",
        "batch",
    ]
    assert "--keep-content" in text
    assert config.spec_of(text) == spec


def test_header_round_trip_and_check(tmp_path: Path) -> None:
    spec = config.ConfigSpec(("tempo", "jaeger"))
    path = tmp_path / "c.yaml"
    assert config.write(path, spec) is True
    assert config.write(path, spec) is False
    assert config.spec_of(path.read_text()) == spec
    assert config.is_current(path)
    path.write_text(path.read_text().replace("batch:\n", "batch:\n    timeout: 1s\n", 1))
    assert not config.is_current(path)
    result = runner.invoke(app, ["collector", "config", "--check", str(path)])
    assert result.exit_code == 1


@pytest.mark.parametrize("bad", [(), ("splunk",), ("tempo", "tempo")])
def test_invalid_specs(bad: tuple[str, ...]) -> None:
    with pytest.raises(config.ConfigError):
        config.ConfigSpec(bad)


def test_cli_prints_and_rejects_unknown_backend() -> None:
    ok = runner.invoke(app, ["collector", "config", "-b", "jaeger"])
    assert ok.exit_code == 0
    assert "otlp/jaeger" in ok.output
    bad = runner.invoke(app, ["collector", "config", "-b", "nope"])
    assert bad.exit_code == 2
    assert "unknown backends" in bad.output


def test_checked_in_configs_are_current() -> None:
    assert {p.name for p in CHECKED_IN} >= {
        "cloudwatch-otlp.yaml",
        "langfuse.yaml",
        "datadog.yaml",
        "tempo.yaml",
        "jaeger.yaml",
        "multi-backend.yaml",
    }
    result = runner.invoke(app, ["collector", "config", "--check", *map(str, CHECKED_IN)])
    assert result.exit_code == 0, result.output


# -- redaction ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("pattern", "name"),
    [
        ("gen_ai.*.message", "gen_ai.user.message"),
        ("gen_ai.*.message", "gen_ai.tool.message"),
        ("gen_ai.*.message", "gen_ai.user.messages"),
        ("gen_ai.*.message", "gen_aiXuser.message"),
        ("gen_ai.prompt.*", "gen_ai.prompt.0.content"),
        ("gen_ai.prompt.*", "gen_ai.prompt"),
        ("llm.input_messages.*", "llm.input_messages.0.message.role"),
        ("gen_ai.choice", "gen_ai.choice"),
        ("gen_ai.choice", "gen_ai.choices"),
    ],
)
def test_glob_regex_matches_like_fnmatch(pattern: str, name: str) -> None:
    import re

    assert bool(re.search(redaction.glob_regex(pattern), name)) == fnmatch.fnmatchcase(
        name, pattern
    )


def test_redaction_covers_the_default_policy() -> None:
    text = redaction.render()
    for name in DEFAULT_POLICY.content_attributes:
        assert (name if "*" not in name else name.split("*")[0].replace(".", "\\\\.")) in text
    assert len(redaction.event_conditions()) == len(DEFAULT_POLICY.content_events)
    assert len(redaction.event_statements()) == len(DEFAULT_POLICY.content_event_keys)


def test_collector_redaction_implements_remove() -> None:
    with pytest.raises(ValueError, match="content='remove'"):
        redaction.render(RedactionPolicy(content="mask"))
    with pytest.raises(ValueError, match="character classes"):
        redaction.glob_regex("gen_ai.[ab]")


# -- integration: real Collector and Jaeger ------------------------------------------------------

ENV = {
    "AWS_ACCESS_KEY_ID": "AKIDEXAMPLE",
    "AWS_SECRET_ACCESS_KEY": "example",
    "AWS_REGION": "us-east-1",
    "AGENTIC_OBSERVABILITY_AWS_LOG_GROUP": "aoa-test",
    "LANGFUSE_AUTH": "cGs6c2s=",
    "DD_API_KEY": "example",
    "TEMPO_OTLP_ENDPOINT": "tempo:4317",
    "JAEGER_OTLP_ENDPOINT": "jaeger:4317",
}


def _env_args(env: dict[str, str]) -> list[str]:
    return [a for k, v in env.items() for a in ("-e", f"{k}={v}")]


@pytest.mark.integration
@pytest.mark.skipif(not docker_available(), reason="needs Docker")
@pytest.mark.parametrize("path", CHECKED_IN, ids=lambda p: p.name)
def test_collector_accepts_checked_in_config(path: Path) -> None:
    result = subprocess.run(
        ["docker", "run", "--rm", *_env_args(ENV), "-v", f"{path}:/c.yaml:ro",
         COLLECTOR_IMAGE, "validate", "--config=/c.yaml"],
        capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr[-2000:]


def _wait_http(url: str, timeout: float = 30) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url, timeout=1)  # noqa: S310
            return
        except urllib.error.HTTPError:
            return  # listening
        except OSError:
            time.sleep(0.5)
    raise TimeoutError(url)


def _wait_lines(path: Path, n: int, timeout: float = 20) -> None:
    """Wait until the Collector file exporter has written ``n`` complete JSON lines."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if path.exists():
            lines = path.read_text().splitlines()
            try:
                if len(lines) >= n and all(json.loads(ln) for ln in lines):
                    return
            except json.JSONDecodeError:
                pass
        time.sleep(0.5)
    raise TimeoutError(path)


REDACTION_FIXTURES = [
    "strands/1.68.0/default/single_agent_tool.json",
    "strands/1.68.0/default/tool_error.json",
    "strands/1.68.0/gen_ai_latest_experimental/single_agent_tool.json",
]


@pytest.mark.integration
@pytest.mark.skipif(not docker_available(), reason="needs Docker")
def test_collector_redaction_matches_sdk_redaction(tmp_path: Path) -> None:
    """The generated redaction processors remove what the SDK redactor removes."""
    out = tmp_path / "out"
    out.mkdir()
    out.chmod(0o777)
    (tmp_path / "config.yaml").write_text(
        "receivers:\n  otlp:\n    protocols:\n      http:\n        endpoint: 0.0.0.0:4318\n"
        f"processors:\n{redaction.render()}"
        "exporters:\n  file:\n    path: /out/traces.json\n"
        "service:\n  pipelines:\n    traces:\n      receivers: [otlp]\n"
        f"      processors: [{redaction.FILTER}, {redaction.TRANSFORM}]\n      exporters: [file]\n"
    )
    name = f"aoa-redact-test-{int(time.time())}"
    subprocess.run(
        ["docker", "run", "-d", "--name", name, "-p", "127.0.0.1:14321:4318",
         "-v", f"{tmp_path / 'config.yaml'}:/etc/cfg.yaml:ro", "-v", f"{out}:/out",
         COLLECTOR_IMAGE, "--config=/etc/cfg.yaml"],
        check=True, capture_output=True,
    )  # fmt: skip
    try:
        _wait_http("http://127.0.0.1:14321/v1/traces")
        for f in REDACTION_FIXTURES:
            result = runner.invoke(
                app,
                ["telemetry", "send", "--raw", "--endpoint", "http://127.0.0.1:14321",
                 str(FIXTURES / f)],
            )  # fmt: skip
            assert result.exit_code == 0, result.output
        _wait_lines(out / "traces.json", len(REDACTION_FIXTURES))
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)

    collected = {s.span_id: s for s in otlp_json.load(out / "traces.json").spans()}
    # Name-based redaction only: detectors and stack-trace trimming run in the SDK and CLI.
    sdk = Pipeline(
        PipelineConfig(
            normalize=False,
            enrich_session=False,
            classify_errors=False,
            failure_taxonomy=False,
            fingerprint_tools=False,
            cost=False,
            redaction=RedactionPolicy(detectors=(), stacktrace_paths="keep"),
        )
    )
    for f in REDACTION_FIXTURES:
        for s in sdk.process_batch(otlp_json.load(FIXTURES / f)).spans():
            c = collected[s.span_id]
            assert c.attributes == s.attributes, json.dumps([f, s.name])
            assert [(e.name, e.attributes) for e in c.events] == [
                (e.name, e.attributes) for e in s.events
            ], json.dumps([f, s.name])


@pytest.mark.integration
@pytest.mark.skipif(not docker_available(), reason="needs Docker")
def test_generated_jaeger_config_end_to_end(tmp_path: Path) -> None:
    """telemetry send → generated Collector config → Jaeger v2, read back over the Jaeger API."""
    stamp = int(time.time())
    net, jaeger, collector = f"aoa-e2e-{stamp}", f"aoa-jaeger-{stamp}", f"aoa-col-{stamp}"
    cfg = CONFIG_DIR / "jaeger.yaml"
    fixture = FIXTURES / "strands/1.68.0/gen_ai_latest_experimental/multi_agent_graph.json"
    subprocess.run(["docker", "network", "create", net], check=True, capture_output=True)
    try:
        subprocess.run(
            ["docker", "run", "-d", "--name", jaeger, "--network", net,
             "-p", "127.0.0.1:16688:16686", JAEGER_IMAGE],
            check=True, capture_output=True,
        )  # fmt: skip
        subprocess.run(
            ["docker", "run", "-d", "--name", collector, "--network", net,
             "-p", "127.0.0.1:14322:4318",
             *_env_args({"JAEGER_OTLP_ENDPOINT": f"{jaeger}:4317", "JAEGER_INSECURE": "true"}),
             "-v", f"{cfg}:/c.yaml:ro", COLLECTOR_IMAGE, "--config=/c.yaml"],
            check=True, capture_output=True,
        )  # fmt: skip
        _wait_http("http://127.0.0.1:14322/v1/traces")
        _wait_http("http://127.0.0.1:16688/")
        result = runner.invoke(
            app, ["telemetry", "send", "--raw", "--endpoint", "http://127.0.0.1:14322",
                  str(fixture)],
        )  # fmt: skip
        assert result.exit_code == 0, result.output
        trace_id = next(otlp_json.load(fixture).spans()).trace_id
        data: dict[str, Any] = {}
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:16688/api/traces/{trace_id}", timeout=2
                ) as r:
                    data = json.load(r)
                if data.get("data") and len(data["data"][0]["spans"]) == len(
                    otlp_json.load(fixture)
                ):
                    break
            except OSError:
                pass
            time.sleep(1)
    finally:
        subprocess.run(["docker", "rm", "-f", collector, jaeger], capture_output=True, check=False)
        subprocess.run(["docker", "network", "rm", net], capture_output=True, check=False)

    spans = data["data"][0]["spans"]
    assert len(spans) == len(otlp_json.load(fixture))
    for s in spans:
        tags = {t["key"]: t["value"] for t in s["tags"]}
        assert "gen_ai.system" not in tags
        assert tags.get("gen_ai.provider.name") != "strands-agents"
        assert not {k for k in tags if k in DEFAULT_POLICY.content_attributes}
        events = {f["value"] for log in s["logs"] for f in log["fields"] if f["key"] == "event"}
        assert "gen_ai.client.inference.operation.details" not in events


def test_redaction_processor_errors_drop_data() -> None:
    cfg = _parse(config.ConfigSpec(("tempo",)))
    for name in (redaction.FILTER, redaction.TRANSFORM):
        assert cfg["processors"][name]["error_mode"] == "propagate"
