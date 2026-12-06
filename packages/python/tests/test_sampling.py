"""AI tail sampling: generated config, real Collector acceptance and decisions (no AWS)."""

from __future__ import annotations

import json
import subprocess
import time
import urllib.request
from pathlib import Path

import pytest
import yaml
from conftest import docker_available
from test_behavior import batch, span
from test_collector_config import COLLECTOR_IMAGE, ENV, _env_args, _wait_http
from typer.testing import CliRunner

from agentic_observability_aws.cli.main import app
from agentic_observability_aws.core import otlp_json
from agentic_observability_aws.integrations.collector.config import ConfigSpec, render, spec_of
from agentic_observability_aws.integrations.collector.sampling import processor
from agentic_observability_aws.observability.behavior import BEHAVIOR_FLAG


def test_sampling_is_opt_in_and_follows_redaction() -> None:
    spec = ConfigSpec(("tempo",), tail_sampling=True)
    text = render(spec)
    assert spec_of(text) == spec
    cfg = yaml.safe_load(text)
    assert cfg["service"]["pipelines"]["traces"]["processors"] == [
        "memory_limiter",
        "transform/genai",
        "filter/content_events",
        "transform/redact",
        "tail_sampling/ai",
        "batch",
    ]
    assert "tail_sampling/ai" not in render(ConfigSpec(("tempo",)))
    assert cfg["processors"]["tail_sampling/ai"] == processor()["tail_sampling/ai"]
    result = CliRunner().invoke(app, ["collector", "config", "-b", "jaeger", "--tail-sampling"])
    assert result.exit_code == 0 and "tail_sampling/ai" in result.stdout


@pytest.mark.integration
@pytest.mark.skipif(not docker_available(), reason="needs Docker")
def test_collector_accepts_sampling_config(tmp_path: Path) -> None:
    path = tmp_path / "sampling.yaml"
    path.write_text(render(ConfigSpec(("cloudwatch", "tempo", "jaeger"), tail_sampling=True)))
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            *_env_args(ENV),
            "-v",
            f"{path}:/c.yaml:ro",
            COLLECTOR_IMAGE,
            "validate",
            "--config=/c.yaml",
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]


@pytest.mark.integration
@pytest.mark.skipif(not docker_available(), reason="needs Docker")
def test_real_sampling_decisions(tmp_path: Path) -> None:
    """Keep error, slow, anomaly and decimal cost; reject ordinary trace with baseline disabled."""
    cfg = yaml.safe_load(render(ConfigSpec(("tempo",), tail_sampling=True)))
    sample = cfg["processors"]["tail_sampling/ai"]
    sample["decision_wait"] = "1s"
    sample["policies"][-1]["probabilistic"]["sampling_percentage"] = 0
    cfg["exporters"] = {"file": {"path": "/out/traces.json"}}
    cfg["service"]["pipelines"]["traces"]["exporters"] = ["file"]
    cfg["processors"]["batch"]["timeout"] = "100ms"
    out = tmp_path / "out"
    out.mkdir()
    out.chmod(0o777)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(cfg))
    name = f"aoa-sampling-{time.time_ns()}"
    subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--name",
            name,
            "-p",
            "127.0.0.1:14323:4318",
            "-v",
            f"{path}:/c.yaml:ro",
            "-v",
            f"{out}:/out",
            COLLECTOR_IMAGE,
            "--config=/c.yaml",
        ],
        capture_output=True,
        check=True,
    )
    try:
        _wait_http("http://127.0.0.1:14323/v1/traces")
        spans = [span(i) for i in range(1, 6)]
        for i, s in enumerate(spans, 1):
            s.trace_id = f"{i:032x}"
        spans[0].status.code = "STATUS_CODE_ERROR"
        spans[1].end_time_unix_nano = 30_001_000_001
        spans[2].attributes[BEHAVIOR_FLAG] = True
        spans[3].attributes["agentic_observability_aws.cost.estimate_usd"] = 0.06
        req = urllib.request.Request(
            "http://127.0.0.1:14323/v1/traces",
            data=otlp_json.dumps(batch(*spans)).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as response:  # noqa: S310 - fixed localhost URL
            assert response.status == 200
            assert not json.loads(response.read()).get("partialSuccess")
        deadline = time.monotonic() + 15
        collected = set()
        while time.monotonic() < deadline:
            if (out / "traces.json").exists():
                try:
                    collected = {s.trace_id for s in otlp_json.load(out / "traces.json").spans()}
                except (otlp_json.OtlpJsonError, json.JSONDecodeError):
                    pass
                if len(collected) >= 4:
                    break
            time.sleep(0.2)
        logs = subprocess.run(["docker", "logs", name], capture_output=True, text=True, check=False)
        assert collected == {s.trace_id for s in spans[:4]}, logs.stderr[-6000:]
        assert "SECRET payload" not in (out / "traces.json").read_text()
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
