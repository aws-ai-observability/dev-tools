"""Reliability evidence, CloudWatch API contract, privacy and CLI gates (no network)."""

from __future__ import annotations

import json
from unittest.mock import Mock

import botocore.session
import pytest
from botocore.validate import validate_parameters
from conftest import REPO
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from pydantic import ValidationError
from typer.testing import CliRunner

from agentic_observability_aws import (
    ReliabilityConfig,
    application_signals_slo,
    emit_sli_counters,
    evaluate_gate,
    sli_counters,
)
from agentic_observability_aws.cli.main import app
from agentic_observability_aws.core.otlp_json import dumps, loads

CASES = REPO / "tests/reliability/cases"


def load_case(name="pass"):
    case = json.loads((CASES / f"{name}.json").read_text())
    return loads(json.dumps(case["otlp"])), ReliabilityConfig.model_validate(case["config"])


@pytest.mark.parametrize("path", sorted(CASES.glob("*.json")), ids=lambda p: p.stem)
def test_shared_goldens_and_aws_contract(path):
    batch, cfg = load_case(path.stem)
    before = dumps(batch)
    report = {"gate": evaluate_gate(batch, cfg), "slo": application_signals_slo(cfg)}
    golden = json.loads((REPO / "tests/golden/reliability@1" / path.name).read_text())
    assert report == golden
    assert dumps(batch) == before
    for rs in batch.resource_spans:
        for ss in rs.scope_spans:
            ss.spans.reverse()
    assert evaluate_gate(batch, cfg) == report["gate"]
    assert "SYNTHETIC PRIVATE CONTENT" not in json.dumps(report)
    shape = (
        botocore.session.get_session()
        .get_service_model("application-signals")
        .operation_model("CreateServiceLevelObjective")
        .input_shape
    )
    validate_parameters(report["slo"], shape)


def test_outcomes_are_explicit_unknowns_count_bad_and_children_are_excluded():
    batch, cfg = load_case("unknown")
    counts = sli_counters(batch, cfg)
    assert (counts["good"], counts["total"], counts["unknown"]) == (2, 3, 1)
    assert evaluate_gate(batch, cfg)["status"] == "insufficient_data"
    assert evaluate_gate(*load_case("fail"))["status"] == "fail"
    assert evaluate_gate(*load_case("pass"))["status"] == "pass"
    assert evaluate_gate(*load_case("latency"))["good"] == 2
    assert evaluate_gate(*load_case("tools"))["total"] == 3


def test_duplicates_and_invalid_durations():
    batch, cfg = load_case()
    spans = batch.resource_spans[0].scope_spans[0].spans
    spans.append(spans[0])
    with pytest.raises(ValueError, match="duplicate"):
        sli_counters(batch, cfg)
    spans.pop()
    spans[0].end_time_unix_nano = 0
    report = evaluate_gate(batch, cfg)
    assert report["unknown"] == 1
    assert report["total"] == 3
    assert report["status"] == "insufficient_data"


@pytest.mark.parametrize(
    "changes",
    [
        {"target": 0},
        {"target": 1.1},
        {"target": float("nan")},
        {"target": "0.99"},
        {"threshold_ms": 5},
        {"min_samples": 0},
        {"min_samples": True},
        {"extra": "secret"},
        {"burn_rate_windows_minutes": [1, 1]},
        {"burn_rate_windows_minutes": [10081]},
        {"burn_rate_windows_minutes": [False]},
        {"window_days": 31},
        {"namespace": ":invalid"},
        {"sli": "agent.execution.duration"},
        {"period_seconds": 61},
        {"name": "bad/name"},
    ],
)
def test_config_rejects_unsafe_or_ambiguous_input(changes):
    _, cfg = load_case()
    with pytest.raises(ValidationError):
        ReliabilityConfig.model_validate({**cfg.model_dump(), **changes})


def test_real_otel_counters_use_only_the_three_scope_dimensions():
    batch, cfg = load_case("unknown")
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    try:
        meter = provider.get_meter("test")
        emit_sli_counters(batch, cfg, meter)
        data = reader.get_metrics_data()
        points = {
            m.name: m.data.data_points[0]
            for r in data.resource_metrics
            for s in r.scope_metrics
            for m in s.metrics
        }
        assert {k: v.value for k, v in points.items()} == {
            "agent.task.good": 2,
            "agent.task.total": 3,
            "agent.task.unknown": 1,
        }
        assert all(dict(p.attributes) == cfg.dimensions for p in points.values())
        # Repeated batches are increments, not an implicit store or deduplication cache.
        emit_sli_counters(batch, cfg, meter)
        data = reader.get_metrics_data()
        assert (
            next(
                m
                for r in data.resource_metrics
                for s in r.scope_metrics
                for m in s.metrics
                if m.name.endswith(".total")
            )
            .data.data_points[0]
            .value
            == 6
        )
    finally:
        provider.shutdown()


def test_invalid_batch_emits_nothing():
    batch, cfg = load_case()
    batch.resource_spans.append(batch.resource_spans[0])
    meter = Mock()
    with pytest.raises(ValueError):
        emit_sli_counters(batch, cfg, meter)
    meter.create_counter.assert_not_called()


@pytest.mark.parametrize(
    "name,code", [("pass", 0), ("fail", 1), ("unknown", 1), ("empty", 1), ("too-few", 1)]
)
def test_cli_gate_exit_codes(tmp_path, name, code):
    batch, cfg = load_case(name)
    config = tmp_path / "config.json"
    config.write_text(cfg.model_dump_json())
    data = tmp_path / "data.json"
    data.write_text(dumps(batch))
    runner = CliRunner()
    result = runner.invoke(app, ["reliability", "gate", str(data), "--config", str(config)])
    assert result.exit_code == code, result.output
    assert json.loads(result.output) == evaluate_gate(batch, cfg)
    slo = runner.invoke(app, ["reliability", "slo", "--config", str(config)])
    assert slo.exit_code == 0
    assert json.loads(slo.output) == application_signals_slo(cfg)


def test_cli_input_errors_hide_config_content(tmp_path):
    config = tmp_path / "bad.yaml"
    config.write_text("target: SYNTHETIC SECRET")
    runner = CliRunner()
    result = runner.invoke(app, ["reliability", "slo", "--config", str(config)])
    assert result.exit_code == 2
    assert "SYNTHETIC SECRET" not in result.output
    result = runner.invoke(app, ["reliability", "slo", "--config", str(tmp_path / "missing")])
    assert result.exit_code == 2
