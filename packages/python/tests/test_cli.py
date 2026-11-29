"""V-08: telemetry validate | normalize | inspect, plus collector and doctor commands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import FIXTURES, REPO
from typer.testing import CliRunner

from agentic_observability_aws.cli import app
from agentic_observability_aws.core import otlp_json
from agentic_observability_aws.processors.validator import weaver

runner = CliRunner()
GRAPH = str(FIXTURES / "strands/1.68.0/default/multi_agent_graph.json")
CONVERSE = str(FIXTURES / "botocore/0.66b2/converse_success.json")
NOW = "2026-11-28T10:00:00Z"


def run(*args: str) -> tuple[int, str, str]:
    r = runner.invoke(app, list(args))
    return r.exit_code, r.stdout, r.stderr


def test_validate_warn_mode_reports_and_exits_zero() -> None:
    code, out, _ = run("telemetry", "validate", GRAPH)
    assert code == 0
    assert "SESSION-ROOT-MISSING" in out and "GENAI-USAGE-DOUBLE-COUNT" in out
    assert "more CONTENT-EVENT-PRESENT" in out  # collapsed past 3 per code


def test_validate_strict_mode_fails_on_warnings() -> None:
    assert run("telemetry", "validate", GRAPH, "--mode", "strict")[0] == 1


def test_validate_json_output_and_omni_profile() -> None:
    code, out, _ = run(
        "telemetry", "validate", GRAPH, "--profile", "omni", "--now", NOW, "--format", "json"
    )
    assert code == 0
    data = json.loads(out)
    assert data["spans"] == 7
    assert "OMNI-ROOT-SESSION-MISSING" in {f["code"] for f in data["findings"]}
    assert data["summary"]["warning"] > 0


def test_validate_min_severity_and_all() -> None:
    _, out, _ = run("telemetry", "validate", GRAPH, "--min-severity", "warning", "--all")
    assert "INFO " not in out and "more " not in out


@pytest.mark.parametrize(
    "args",
    [
        ["telemetry", "validate", "/nonexistent.json"],
        ["telemetry", "validate", GRAPH, "--now", "yesterday"],
    ],
)
def test_validate_input_errors_exit_two(args: list[str]) -> None:
    assert run(*args)[0] == 2


def test_validate_conformance_without_weaver(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(weaver.shutil, "which", lambda _name: None)
    code, _, err = run("telemetry", "validate", CONVERSE, "--conformance")
    assert code == 2 and "Weaver not found" in err


def test_normalize_then_validate_strict_passes(tmp_path: Path) -> None:
    out, report = tmp_path / "n.json", tmp_path / "r.json"
    code, _, err = run("telemetry", "normalize", GRAPH, "-o", str(out), "--report", str(report))
    assert code == 0
    assert "enrich-root-session-id x1" in err
    assert "GENAI-PROVIDER-UNKNOWN" in err
    rep = json.loads(report.read_text())
    assert rep["mapping"] == "otel-genai@0.1.0"
    assert {c["rule"] for c in rep["changes"]} >= {"rename-gen-ai-system", "redact"}
    code, _, _ = run(
        "telemetry", "validate", str(out), "--profile", "omni", "--now", NOW, "--mode", "strict"
    )
    assert code == 0


def test_normalize_to_stdout_with_options() -> None:
    code, out, _ = run("telemetry", "normalize", GRAPH, "--no-redact", "--no-enrich")
    assert code == 0
    batch = otlp_json.loads(out)
    root = next(s for s in batch.spans() if s.name == "invoke_graph")
    assert "session.id" not in root.attributes
    assert root.events  # not redacted


def test_normalize_mask_mode() -> None:
    _, out, _ = run("telemetry", "normalize", GRAPH, "--content", "mask")
    events = [e for s in otlp_json.loads(out).spans() for e in s.events]
    assert events and all(set(e.attributes.values()) == {"[REDACTED]"} for e in events)


def test_normalize_bad_mapping() -> None:
    code, _, err = run("telemetry", "normalize", GRAPH, "--mapping", "otel-genai@9.9.9")
    assert code == 2 and "not found" in err


def test_inspect_text_and_json() -> None:
    code, out, _ = run("telemetry", "inspect", GRAPH)
    assert code == 0
    assert "model tokens: 270 in / 11 out" in out
    assert "└─ invoke_agent writer_agent" in out
    code, out, _ = run("telemetry", "inspect", GRAPH, "--format", "json")
    (trace,) = json.loads(out)["traces"]
    assert trace["model_input_tokens"] == 270 and trace["sessions"] == ["synthetic-session-0001"]


def test_collector_ottl_print_and_check(tmp_path: Path) -> None:
    code, out, _ = run("collector", "ottl")
    assert code == 0 and "transform/genai:" in out
    assert (
        run("collector", "ottl", "--check", str(REPO / "collector/config/cloudwatch-otlp.yaml"))[0]
        == 0
    )
    stale = tmp_path / "c.yaml"
    from agentic_observability_aws.integrations.collector import ottl

    stale.write_text(f"processors:\n{ottl.BEGIN}\n{ottl.END}\n")
    assert run("collector", "ottl", "--check", str(stale))[0] == 1
    assert run("collector", "ottl", "--write", str(stale))[0] == 0
    assert run("collector", "ottl", "--check", str(stale))[0] == 0


def test_doctor_runs_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "true")
    code, out, _ = run("doctor", "--json")
    checks = {c["name"]: c for c in json.loads(out)}
    assert checks["content capture flags"]["status"] == "warn"
    assert checks["tracer provider"]["status"] == "info"
    assert code in (0, 1)
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    code, out, _ = run("doctor", "omni", "--offline")
    assert "xray.us-east-1.amazonaws.com" in out
    assert "Transaction Search" in out


# --- v0.2: diagnose, cost and classification flags ------------------------------------------------

THROTTLED = str(FIXTURES / "botocore/0.66b2/converse_throttled.json")
TOOL_ERROR = str(FIXTURES / "strands/1.68.0/default/tool_error.json")


def test_diagnose_text_and_strict() -> None:
    code, out, _ = run("telemetry", "diagnose", THROTTLED, TOOL_ERROR)
    assert code == 0
    assert "FAILED: infrastructure (high confidence)" in out
    assert "RECOVERED: tool (high confidence)" in out
    code, _, _ = run("telemetry", "diagnose", "--strict", THROTTLED)
    assert code == 1
    code, _, _ = run("telemetry", "diagnose", "--strict", TOOL_ERROR)
    assert code == 0


def test_diagnose_json_has_cost_notes() -> None:
    code, out, _ = run("telemetry", "diagnose", CONVERSE, "--format", "json")
    assert code == 0
    doc = json.loads(out)
    assert doc["price_table"] == "aws-bedrock@20261129014822"
    assert doc["traces"][0]["diagnosis"] is None
    assert doc["cost_notes"][0]["code"] == "COST-NOT-ESTIMATED"


def test_diagnose_bad_price_table() -> None:
    code, _, err = run("telemetry", "diagnose", CONVERSE, "--price-table", "nope@1")
    assert code == 2 and "price table not found" in err


def test_normalize_report_includes_diagnoses(tmp_path: Path) -> None:
    rep = tmp_path / "report.json"
    code, _, _ = run(
        "telemetry", "normalize", THROTTLED, "-o", str(tmp_path / "o.json"), "--report", str(rep)
    )
    assert code == 0
    doc = json.loads(rep.read_text())
    assert doc["diagnoses"][0]["category"] == "infrastructure"
    code, _, _ = run(
        "telemetry",
        "normalize",
        THROTTLED,
        "-o",
        str(tmp_path / "p.json"),
        "--no-classify",
        "--no-cost",
        "--region",
        "us-west-2",
    )
    assert code == 0
    out = (tmp_path / "p.json").read_text()
    assert "error.class" not in out and "failure.category" not in out


def test_doctor_agentcore_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_OBSERVABILITY_ENABLED", raising=False)
    monkeypatch.delenv("OTEL_RESOURCE_ATTRIBUTES", raising=False)
    code, out, _ = run("doctor", "agentcore")
    assert code == 0 and "AgentCore" in out
