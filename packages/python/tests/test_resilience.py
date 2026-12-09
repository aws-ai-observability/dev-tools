"""Offline experiment contracts, metrics, malformed data and privacy boundaries."""

from __future__ import annotations

import json

import pytest
from conftest import REPO
from pydantic import ValidationError
from typer.testing import CliRunner

from agentic_observability_aws import (
    Experiment,
    Pipeline,
    ResilienceOptions,
    annotate_experiment,
    compare_experiment,
    dump_otlp_json,
)
from agentic_observability_aws.cli.main import app
from agentic_observability_aws.core.otlp_json import loads
from agentic_observability_aws.core.specs import specifications_dir
from agentic_observability_aws.reliability.resilience import PREFIX

CASES = REPO / "tests/chaos/cases"


def load_case(name="recovered"):
    case = json.loads((CASES / f"{name}.json").read_text())
    return loads(json.dumps(case["otlp"])), Experiment.model_validate(case["experiment"])


@pytest.mark.parametrize("path", sorted(CASES.glob("*.json")), ids=lambda p: p.stem)
def test_fixture_goldens_are_pure_order_independent_and_redaction_stable(path):
    batch, exp = load_case(path.stem)
    original = dump_otlp_json(batch)
    report = compare_experiment(batch, exp)
    assert report == json.loads((REPO / "tests/golden/resilience@1" / path.name).read_text())
    assert dump_otlp_json(batch) == original
    batch.resource_spans.reverse()
    assert compare_experiment(batch, exp) == report
    assert compare_experiment(Pipeline().process_batch(batch), exp) == report
    assert "SYNTHETIC PRIVATE CONTENT" not in json.dumps(report)
    assert "synthetic request" not in json.dumps(report)


def test_metrics_count_requests_not_children_and_recovery_is_observed():
    batch, exp = load_case()
    report = compare_experiment(batch, exp)
    assert report["phases"]["baseline"]["requests"] == 3
    assert report["phases"]["experiment"]["failed"] == 3
    assert report["comparison"]["latency_p95_change_pct"] == 400
    assert report["comparison"]["failure_rate_change_pp"] == 100
    assert report["comparison"]["degraded"] is True
    assert report["recovery"] == {
        "status": "recovered",
        "time_to_recovery_ms": 100,
        "stable_samples": 3,
    }
    assert compare_experiment(*load_case("not-recovered"))["recovery"]["status"] == "not_observed"
    assert compare_experiment(*load_case("latency-only"))["comparison"]["degraded"] is True
    assert compare_experiment(*load_case("no-effect"))["recovery"]["status"] == "not_needed"
    assert compare_experiment(*load_case("unknown"))["comparison"]["status"] == "insufficient_data"
    assert compare_experiment(*load_case("empty"))["comparison"]["degraded"] is None
    zero = compare_experiment(*load_case("zero-baseline"))
    assert zero["comparison"]["degraded"] and zero["comparison"]["latency_p95_change_pct"] is None
    json.dumps(zero, allow_nan=False)


def test_annotation_is_explicit_idempotent_and_conflicts_are_excluded():
    batch, exp = load_case()
    before = compare_experiment(batch, exp)
    result = annotate_experiment(batch, exp)
    assert result == {"annotated_traces": 9, "excluded_traces": {}}
    saved = dump_otlp_json(batch)
    assert annotate_experiment(batch, exp) == result
    assert dump_otlp_json(batch) == saved
    assert compare_experiment(batch, exp) == before
    assert {s.attributes[PREFIX + "phase"] for s in batch.spans()} == {
        "baseline",
        "experiment",
        "recovery",
    }
    span = next(batch.spans())
    span.attributes[PREFIX + "id"] = "other"
    assert annotate_experiment(batch, exp)["excluded_traces"] == {"annotation_conflict": 1}
    assert span.attributes[PREFIX + "id"] == "other"


@pytest.mark.parametrize(
    "mutation, reason",
    [
        ("service", "service_mismatch"),
        ("missing", "invalid_trace"),
        ("duplicate", "invalid_trace"),
        ("cycle", "invalid_trace"),
        ("zero", "invalid_trace"),
        ("outside", "outside_windows"),
        ("crosses", "outside_windows"),
        ("multi-root", "root_count"),
        ("child-time", "invalid_trace"),
    ],
)
def test_bad_or_unrelated_trace_is_excluded_without_poisoning_other_samples(mutation, reason):
    batch, exp = load_case()
    root, child = list(batch.spans())[:2]
    if mutation == "service":
        root.resource.attributes["service.name"] = "other"
    if mutation == "missing":
        child.parent_span_id = "f" * 16
    if mutation == "duplicate":
        child.span_id = root.span_id
    if mutation == "cycle":
        child.parent_span_id = child.span_id
    if mutation == "zero":
        root.start_time_unix_nano = 0
    if mutation == "outside":
        root.start_time_unix_nano = root.end_time_unix_nano = int(exp.recovery.end_unix_nano)
    if mutation == "crosses":
        root.end_time_unix_nano = int(exp.baseline.end_unix_nano) + 1
    if mutation == "multi-root":
        child.parent_span_id = ""
    if mutation == "child-time":
        child.end_time_unix_nano = root.end_time_unix_nano + 1
    # outside timestamp mutation also moves the child, so only window classification applies.
    if mutation == "outside":
        child.start_time_unix_nano = child.end_time_unix_nano = root.end_time_unix_nano
    r = compare_experiment(batch, exp)
    assert r["excluded_traces"] == {reason: 1}
    assert sum(v["requests"] for v in r["phases"].values()) == 8


def test_recovery_rejects_relapse_equal_timestamp_failure_and_unknown():
    for code in ["STATUS_CODE_ERROR", "STATUS_CODE_UNSET"]:
        batch, exp = load_case()
        roots = [s for s in batch.spans() if s.is_root]
        roots[-1].status.code = code
        r = compare_experiment(batch, exp)
        assert r["recovery"]["status"] == "not_observed"
        assert r["recovery"]["stable_samples"] == 0
    batch, exp = load_case()
    roots = [s for s in batch.spans() if s.is_root]
    # Healthy work at the same completion as a failure cannot imply recovery after it.
    roots[-3].end_time_unix_nano = roots[-1].end_time_unix_nano
    roots[-3].status.code = "STATUS_CODE_ERROR"
    r = compare_experiment(batch, exp, ResilienceOptions(recovery_consecutive=1))
    assert r["recovery"]["status"] == "not_observed"


def test_sparse_recovery_and_exact_window_boundaries():
    batch, exp = load_case()
    r = compare_experiment(batch, exp, ResilienceOptions(recovery_consecutive=4))
    assert r["recovery"]["status"] == "insufficient_data"
    root, child = list(batch.spans())[:2]
    # Ending exactly at the boundary is contained; starting there belongs to the next window.
    root.end_time_unix_nano = int(exp.baseline.end_unix_nano)
    assert not compare_experiment(batch, exp)["excluded_traces"]
    root.start_time_unix_nano = root.end_time_unix_nano
    child.start_time_unix_nano = child.end_time_unix_nano = root.end_time_unix_nano
    r = compare_experiment(batch, exp)
    assert r["phases"]["baseline"]["requests"] == 2
    assert r["phases"]["experiment"]["requests"] == 4


@pytest.mark.parametrize(
    "field,value",
    [
        ("id", "secret\ntext"),
        ("id", ""),
        ("tool", "shell"),
        ("schema_version", 1),
        ("fault", "arbitrary payload"),
        ("unexpected", "data"),
    ],
)
def test_metadata_rejects_unbounded_or_unknown_values(field, value):
    _, exp = load_case()
    data = exp.model_dump()
    data[field] = value
    with pytest.raises(ValidationError):
        Experiment.model_validate(data)


@pytest.mark.parametrize("value", ["0", "-1", "1.2", "18446744073709551616", 123, True])
def test_window_rejects_invalid_ns(value):
    _, exp = load_case()
    data = exp.model_dump()
    data["recovery"]["end_unix_nano"] = value
    with pytest.raises(ValidationError):
        Experiment.model_validate(data)


def test_window_order_and_schema_freshness():
    _, exp = load_case()
    data = exp.model_dump()
    data["baseline"]["end_unix_nano"] = data["experiment"]["end_unix_nano"]
    with pytest.raises(ValidationError):
        Experiment.model_validate(data)
    assert Experiment.model_json_schema() == json.loads(
        (specifications_dir() / "telemetry-schemas/experiment.schema.json").read_text()
    )


@pytest.mark.parametrize(
    "opts",
    [
        {"min_samples": True},
        {"min_samples": 0},
        {"recovery_consecutive": 2.5},
        {"latency_tolerance_pct": float("nan")},
        {"failure_tolerance_pp": float("inf")},
        {"failure_tolerance_pp": True},
        {"latency_tolerance_pct": -1},
    ],
)
def test_invalid_options(opts):
    with pytest.raises(ValueError):
        ResilienceOptions(**opts)


def test_cli_and_redacted_annotations(tmp_path):
    runner = CliRunner()
    example = REPO / "examples/chaos"
    args = [
        "telemetry",
        "compare",
        str(example / "mock-traces.json"),
        "--experiment",
        str(example / "experiment.json"),
        "--format",
        "json",
    ]
    r = runner.invoke(app, [*args, "--strict"])
    assert r.exit_code == 1, r.output
    assert json.loads(r.stdout)["recovery"]["status"] == "recovered"
    output = tmp_path / "annotated.json"
    assert runner.invoke(app, [*args, "--annotated-output", str(output)]).exit_code == 0
    assert "SYNTHETIC PRIVATE CONTENT" not in output.read_text()
    assert PREFIX + "phase" in output.read_text()
    bad = tmp_path / "bad.json"
    bad.write_text('{"secret":"do not echo this"}')
    r = runner.invoke(
        app, ["telemetry", "compare", str(example / "mock-traces.json"), "--experiment", str(bad)]
    )
    assert r.exit_code == 2 and "do not echo this" not in r.output


def test_attribute_schema_matches_explicit_annotations():
    from agentic_observability_aws.reliability.resilience import ExperimentAttributes

    batch, experiment = load_case()
    annotate_experiment(batch, experiment)
    for span in batch.spans():
        subset = {k: v for k, v in span.attributes.items() if k.startswith(PREFIX)}
        assert ExperimentAttributes.model_validate(subset).id == experiment.id
    assert ExperimentAttributes.model_json_schema() == json.loads(
        (specifications_dir() / "telemetry-schemas/experiment-attributes.schema.json").read_text()
    )


@pytest.mark.parametrize("field,value", [("trace_id", "bad"), ("span_id", "0" * 16)])
def test_invalid_ids_are_excluded(field, value):
    batch, experiment = load_case()
    # Keep trace membership intact when changing the trace id.
    for span in list(batch.spans())[:2]:
        if field == "trace_id" or span.is_root:
            setattr(span, field, value)
    assert compare_experiment(batch, experiment)["excluded_traces"] == {"invalid_trace": 1}


@pytest.mark.parametrize("field", ["id", "service_name"])
def test_metadata_rejects_trailing_newline(field):
    _, experiment = load_case()
    data = experiment.model_dump()
    data[field] += "\n"
    with pytest.raises(ValidationError):
        Experiment.model_validate(data)


def test_tolerance_equality_and_root_outcome_over_recovered_child():
    batch, experiment = load_case("no-effect")
    roots = [s for s in batch.spans() if s.is_root]
    children = [s for s in batch.spans() if not s.is_root]
    for s in roots[3:6]:
        s.end_time_unix_nano = s.start_time_unix_nano + 120_000_000
    for s in children:
        s.status.code = "STATUS_CODE_ERROR"
    r = compare_experiment(batch, experiment)
    assert r["comparison"]["degraded"] is False
    assert r["phases"]["baseline"]["failure_rate"] == 0
    assert (
        compare_experiment(batch, experiment, ResilienceOptions(latency_tolerance_pct=19))[
            "comparison"
        ]["degraded"]
        is True
    )
    roots[3].status.code = "STATUS_CODE_ERROR"
    r = compare_experiment(batch, experiment, ResilienceOptions(failure_tolerance_pp=34))
    assert r["comparison"]["degraded"] is False
