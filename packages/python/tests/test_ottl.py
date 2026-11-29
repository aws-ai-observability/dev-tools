"""V-12: OTTL generation; Collector-mode output matches the SDK engine where OTTL can express it."""

from __future__ import annotations

import json
import subprocess
import time
import urllib.request
from pathlib import Path

import pytest
from conftest import FIXTURES, REPO, docker_available

from agentic_observability_aws.core import otlp_json
from agentic_observability_aws.integrations.collector import ottl
from agentic_observability_aws.processors.normalizer.mapping import load_mapping
from agentic_observability_aws.processors.pipeline import Pipeline, PipelineConfig

CONFIG = REPO / "collector" / "config" / "cloudwatch-otlp.yaml"
COLLECTOR_IMAGE = "otel/opentelemetry-collector-contrib:0.166.0"


def test_committed_collector_config_is_up_to_date() -> None:
    text = CONFIG.read_text()
    assert ottl.splice(text, ottl.render_for("otel-genai@0.1.0")) == text, (
        "run: agentic-observability-aws collector ottl --write "
        "collector/config/cloudwatch-otlp.yaml"
    )


def test_statements_cover_every_rule() -> None:
    mapping = load_mapping()
    sts = ottl.statements(mapping)
    for rule in mapping.rules:
        assert f"# {rule.id} ({rule.action})" in sts
    real = [s for s in sts if not s.startswith("#")]
    assert all("IsMatch(instrumentation_scope.name" in s for s in real)
    assert any("runs in the SDK and CLI" in s for s in sts)


def test_literals_are_escaped() -> None:
    assert ottl._lit('a"b\\c') == '"a\\"b\\\\c"'
    assert ottl._lit(True) == "true" and ottl._lit(3) == "3"


def test_splice_requires_markers() -> None:
    with pytest.raises(ValueError, match="BEGIN generated"):
        ottl.splice("processors: {}\n", "x")


def test_write_reports_changes(tmp_path: Path) -> None:
    cfg = tmp_path / "c.yaml"
    cfg.write_text(f"processors:\n{ottl.BEGIN}\n{ottl.END}\n")
    assert ottl.write(cfg, "otel-genai@0.1.0") is True
    assert ottl.write(cfg, "otel-genai@0.1.0") is False


FIXTURES_FOR_COLLECTOR = [
    "strands/1.68.0/default/single_agent_tool.json",
    "strands/1.68.0/gen_ai_latest_experimental/multi_agent_graph.json",
    "botocore/0.66b2/converse_success.json",
]


@pytest.mark.integration
@pytest.mark.skipif(not docker_available(), reason="needs Docker")
def test_collector_output_matches_sdk_engine(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    out.chmod(0o777)
    (tmp_path / "config.yaml").write_text(
        "receivers:\n  otlp:\n    protocols:\n      http:\n        endpoint: 0.0.0.0:4318\n"
        f"processors:\n{ottl.render_for('otel-genai@0.1.0')}"
        "exporters:\n  file:\n    path: /out/traces.json\n"
        "service:\n  pipelines:\n    traces:\n      receivers: [otlp]\n"
        "      processors: [transform/genai]\n      exporters: [file]\n"
    )
    name = f"aoa-otelcol-test-{int(time.time())}"
    subprocess.run(
        ["docker", "run", "-d", "--name", name, "-p", "127.0.0.1:14319:4318",
         "-v", f"{tmp_path / 'config.yaml'}:/etc/cfg.yaml:ro", "-v", f"{out}:/out",
         COLLECTOR_IMAGE, "--config=/etc/cfg.yaml"],
        check=True, capture_output=True,
    )  # fmt: skip
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen("http://127.0.0.1:14319/v1/traces", timeout=1)
            except urllib.error.HTTPError:
                break  # listener is up (405 for GET)
            except OSError:
                time.sleep(0.5)
        for f in FIXTURES_FOR_COLLECTOR:
            req = urllib.request.Request(
                "http://127.0.0.1:14319/v1/traces",
                data=(FIXTURES / f).read_bytes(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            assert urllib.request.urlopen(req, timeout=10).status == 200  # noqa: S310
        deadline = time.time() + 20
        while time.time() < deadline:
            lines = (
                (out / "traces.json").read_text().splitlines()
                if (out / "traces.json").exists()
                else []
            )
            if len(lines) >= len(FIXTURES_FOR_COLLECTOR):
                break
            time.sleep(0.5)
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)

    collected = {s.span_id: s for s in otlp_json.load(out / "traces.json").spans()}
    # Session enrichment, classification, fingerprints and cost run in the SDK/CLI (documented).
    engine = Pipeline(
        PipelineConfig(
            enrich_session=False,
            classify_errors=False,
            failure_taxonomy=False,
            fingerprint_tools=False,
            cost=False,
            redaction=None,
        )
    )
    for f in FIXTURES_FOR_COLLECTOR:
        for s in engine.process_batch(otlp_json.load(FIXTURES / f)).spans():
            c = collected[s.span_id]
            if s.operation == "invoke_agent":  # usage_rollup runs in the SDK/CLI (documented)
                rolled = {
                    k for k in s.attributes if k.startswith("agentic_observability_aws.rollup.")
                }
                assert rolled
                assert {k: v for k, v in s.attributes.items() if k not in rolled} == {
                    k: v for k, v in c.attributes.items() if not k.startswith("gen_ai.usage.")
                }
            else:
                assert c.attributes == s.attributes, json.dumps([s.name, f])
