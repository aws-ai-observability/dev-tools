"""``telemetry validate | normalize | inspect | diagnose | send`` (V-08, B-04, B-05, A-02, E-05)."""

from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Annotated, Any

import typer

from agentic_observability_aws.core import otlp_json
from agentic_observability_aws.core.findings import Finding, Severity, summarize
from agentic_observability_aws.core.model import Span, TraceBatch
from agentic_observability_aws.core.specs import DEFAULT_MAPPING, DEFAULT_PRICE_TABLE
from agentic_observability_aws.exporters import otlp_http
from agentic_observability_aws.integrations.bedrock.pricing import PricingError
from agentic_observability_aws.observability.behavior import (
    BehaviorOptions,
    analyze_behavior,
    annotate_behavior,
)
from agentic_observability_aws.processors.normalizer.engine import Report
from agentic_observability_aws.processors.normalizer.mapping import MappingError
from agentic_observability_aws.processors.pipeline import Pipeline, PipelineConfig
from agentic_observability_aws.processors.redactor.redactor import RedactionPolicy
from agentic_observability_aws.processors.validator.runner import ValidationOptions, validate
from agentic_observability_aws.processors.validator.weaver import WeaverOptions, WeaverUnavailable

app = typer.Typer(
    help="Validate, normalize, inspect and send OTLP/JSON trace files.", no_args_is_help=True
)

EXIT_FINDINGS = 1
EXIT_INPUT = 2


class Profile(str, Enum):
    core = "core"
    omni = "omni"


class Mode(str, Enum):
    warn = "warn"
    strict = "strict"


class Format(str, Enum):
    text = "text"
    json = "json"


class Content(str, Enum):
    remove = "remove"
    mask = "mask"
    keep = "keep"


def _err(msg: str) -> None:
    typer.echo(msg, err=True)


def _load(paths: list[Path]) -> TraceBatch:
    batch = TraceBatch()
    for p in paths:
        try:
            batch.resource_spans.extend(otlp_json.load(p).resource_spans)
        except (OSError, otlp_json.OtlpJsonError) as e:
            _err(f"error: {p}: {e}")
            raise typer.Exit(EXIT_INPUT) from e
    return batch


def _parse_now(now: str | None) -> int | None:
    if now is None:
        return None
    try:
        dt = datetime.fromisoformat(now.replace("Z", "+00:00"))
    except ValueError as e:
        _err(f"error: --now: not an ISO 8601 timestamp: {now}")
        raise typer.Exit(EXIT_INPUT) from e
    return int(dt.timestamp() * 1_000_000_000)


_LABEL = {Severity.ERROR: "ERROR", Severity.WARNING: "WARN ", Severity.INFO: "INFO "}


def _render_findings(findings: list[Finding], per_code: int | None = 3) -> str:
    lines = []
    shown: Counter[tuple[str, str]] = Counter()
    hidden: Counter[tuple[str, str]] = Counter()
    for f in findings:
        key = (f.source, f.code)
        if per_code is not None and shown[key] >= per_code:
            hidden[key] += 1
            continue
        shown[key] += 1
        where = (
            f" {f.span_name} ({f.span_id})"
            if f.span_id
            else (f" [{f.span_name}]" if f.span_name else "")
        )
        src = "" if f.source == "agentic-observability-aws" else f" <{f.source}>"
        lines.append(f"{_LABEL[f.severity]} {f.code}{src}{where}: {f.message}")
    for (source, code), n in sorted(hidden.items()):
        src = "" if source == "agentic-observability-aws" else f" <{source}>"
        lines.append(f"      … {n} more {code}{src} (use --all to list every finding)")
    counts = summarize(findings)
    by_source = Counter(f.source for f in findings)
    lines.append(
        f"\n{counts['error']} error(s), {counts['warning']} warning(s), {counts['info']} info"
        + (
            f"  [{', '.join(f'{k}: {v}' for k, v in sorted(by_source.items()))}]"
            if findings
            else ""
        )
    )
    return "\n".join(lines)


@app.command("validate")
def validate_cmd(
    files: Annotated[list[Path], typer.Argument(help="OTLP/JSON trace files ('-' for stdin).")],
    profile: Annotated[
        Profile, typer.Option(help="core, or omni to add CloudWatch OTLP / Omni limits.")
    ] = Profile.core,
    mode: Annotated[
        Mode,
        typer.Option(help="warn: report only (exit 0). strict: exit 1 on any error or warning."),
    ] = Mode.warn,
    conformance: Annotated[
        bool,
        typer.Option(
            "--conformance",
            help="Also run OTel Weaver live-check (needs Weaver or Docker, and the "
            "[conformance] extra).",
        ),
    ] = False,
    weaver_binary: Annotated[
        str | None, typer.Option(help="Path to a weaver binary (default: PATH, then Docker).")
    ] = None,
    fmt: Annotated[Format, typer.Option("--format", help="Output format.")] = Format.text,
    now: Annotated[
        str | None, typer.Option(help="Reference time for the omni timestamp window (ISO 8601).")
    ] = None,
    min_severity: Annotated[
        Severity, typer.Option(help="Hide findings below this severity.")
    ] = Severity.INFO,
    show_all: Annotated[
        bool, typer.Option("--all", help="List every finding (text output shows 3 per code).")
    ] = False,
) -> None:
    """Report cross-span, content-exposure and (optionally) Omni and Weaver findings."""
    batch = _load(files)
    opts = ValidationOptions(
        profile=profile.value,
        conformance=conformance,
        weaver=WeaverOptions(binary=weaver_binary),
        now_ns=_parse_now(now),
    )
    try:
        findings = validate(batch, opts)
    except WeaverUnavailable as e:
        _err(f"error: --conformance: {e}")
        raise typer.Exit(EXIT_INPUT) from e
    except RuntimeError as e:
        _err(f"error: Weaver live-check failed: {e}")
        raise typer.Exit(EXIT_INPUT) from e
    shown = [f for f in findings if f.severity.rank >= min_severity.rank]
    if fmt is Format.json:
        typer.echo(
            json.dumps(
                {
                    "summary": summarize(findings),
                    "spans": len(batch),
                    "findings": [f.to_dict() for f in shown],
                },
                indent=2,
            )
        )
    else:
        typer.echo(
            f"{len(batch)} span(s) in {len(batch.traces())} trace(s), profile {profile.value}"
        )
        typer.echo(_render_findings(shown, None if show_all else 3))
    if mode is Mode.strict and any(f.severity is not Severity.INFO for f in findings):
        raise typer.Exit(EXIT_FINDINGS)


@app.command("normalize")
def normalize_cmd(
    file: Annotated[Path, typer.Argument(help="OTLP/JSON trace file ('-' for stdin).")],
    output: Annotated[
        Path | None, typer.Option("-o", "--output", help="Write here instead of stdout.")
    ] = None,
    mapping: Annotated[
        str, typer.Option(help="Mapping profile name or path to a mapping file.")
    ] = DEFAULT_MAPPING,
    content: Annotated[
        Content, typer.Option(help="Content attributes and events: remove (default), mask, keep.")
    ] = Content.remove,
    redact: Annotated[
        bool,
        typer.Option(
            help="Run the redactor (ADR-0004). --no-redact also disables pattern masking."
        ),
    ] = True,
    enrich: Annotated[
        bool, typer.Option(help="Copy session.id onto root spans that lack it.")
    ] = True,
    classify: Annotated[
        bool, typer.Option(help="Add error classes and failure categories (B-05, A-02).")
    ] = True,
    cost: Annotated[
        bool, typer.Option(help="Add cost estimates to Bedrock model and guardrail spans (B-04).")
    ] = True,
    region: Annotated[
        str | None,
        typer.Option(help="Region for cost estimates when spans carry no cloud.region."),
    ] = None,
    report: Annotated[
        Path | None, typer.Option(help="Write the change report (JSON) here.")
    ] = None,
) -> None:
    """Rewrite spans to semantic-conventions-genai v0.1.0, enrich and redact them."""
    batch = _load([file])
    try:
        pipeline = Pipeline(
            PipelineConfig(
                mapping=mapping,
                enrich_session=enrich,
                classify_errors=classify,
                failure_taxonomy=classify,
                cost=cost,
                default_region=region,
                redaction=RedactionPolicy(content=content.value) if redact else None,
            )
        )
    except (MappingError, PricingError) as e:
        _err(f"error: {e}")
        raise typer.Exit(EXIT_INPUT) from e
    rep = Report()
    pipeline.process_batch(batch, rep)
    text = otlp_json.dumps(batch)
    if output is None:
        sys.stdout.write(text)
    else:
        output.write_text(text, encoding="utf-8")
    if report is not None:
        report.write_text(
            json.dumps(
                {
                    "mapping": pipeline.mapping.target,
                    "changes": [c.to_dict() for c in rep.changes],
                    "findings": [f.to_dict() for f in rep.findings],
                    "diagnoses": [d.to_dict() for d in rep.diagnoses],
                    "trace_costs_usd": {k: float(v) for k, v in rep.trace_costs.items()},
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    by_rule = Counter(c.rule for c in rep.changes)
    summary = ", ".join(f"{rule} x{n}" for rule, n in sorted(by_rule.items())) or "no changes"
    _err(f"{len(batch)} span(s): {summary}")
    for f in rep.findings:
        if f.severity is not Severity.INFO:
            _err(f"{_LABEL[f.severity]} {f.code} {f.span_name} ({f.span_id}): {f.message}")


def _duration(s: Span) -> str:
    ns = s.end_time_unix_nano - s.start_time_unix_nano
    if ns < 0 or not s.start_time_unix_nano:
        return "?"
    if ns >= 1_000_000_000:
        return f"{ns / 1e9:.2f} s"
    if ns >= 1_000_000:
        return f"{ns / 1e6:.1f} ms"
    return f"{ns / 1e3:.0f} µs"


_KEY_ATTRS = (
    ("gen_ai.agent.name", "agent"),
    ("gen_ai.request.model", "model"),
    ("gen_ai.provider.name", "provider"),
    ("gen_ai.system", "system"),
    ("gen_ai.tool.name", "tool"),
    ("gen_ai.usage.input_tokens", "in"),
    ("gen_ai.usage.output_tokens", "out"),
    ("error.type", "error"),
)


def _describe(s: Span) -> str:
    kind = s.kind.removeprefix("SPAN_KIND_")
    bits = [f"{k}={s.attributes[a]}" for a, k in _KEY_ATTRS if a in s.attributes]
    if s.status.code == "STATUS_CODE_ERROR":
        bits.append("status=ERROR")
    if s.events:
        bits.append(f"events={len(s.events)}")
    return f"{s.name}  {kind}  {_duration(s)}" + (f"  {' '.join(bits)}" if bits else "")


def _tree(spans: list[Span]) -> list[str]:
    ids = {s.span_id for s in spans}
    children: dict[str, list[Span]] = {}
    tops = []
    for s in spans:
        if s.parent_span_id and s.parent_span_id in ids:
            children.setdefault(s.parent_span_id, []).append(s)
        else:
            tops.append(s)
    lines: list[str] = []

    def walk(s: Span, prefix: str, last: bool, top: bool) -> None:
        branch = "" if top else ("└─ " if last else "├─ ")
        lines.append(f"{prefix}{branch}{_describe(s)}")
        kids = sorted(children.get(s.span_id, []), key=lambda c: c.start_time_unix_nano)
        ext = "" if top else ("   " if last else "│  ")
        for i, c in enumerate(kids):
            walk(c, prefix + ext, i == len(kids) - 1, False)

    for t in sorted(tops, key=lambda c: c.start_time_unix_nano):
        walk(t, "  ", True, True)
    return lines


def _model_tokens(spans: list[Span]) -> tuple[int, int]:
    model = [s for s in spans if s.operation in ("chat", "text_completion", "generate_content")]

    def total(key: str) -> int:
        return sum(v for s in model if isinstance(v := s.attributes.get(key), int))

    return total("gen_ai.usage.input_tokens"), total("gen_ai.usage.output_tokens")


@app.command("inspect")
def inspect_cmd(
    file: Annotated[Path, typer.Argument(help="OTLP/JSON trace file ('-' for stdin).")],
    fmt: Annotated[Format, typer.Option("--format", help="Output format.")] = Format.text,
) -> None:
    """Show each trace as a span tree with GenAI attributes and model-span token totals."""
    batch = _load([file])
    traces = batch.traces()
    summary: list[dict[str, Any]] = []
    for trace_id, spans in traces.items():
        sessions = sorted({str(v) for s in spans if (v := s.attributes.get("session.id"))})
        tin, tout = _model_tokens(spans)
        summary.append(
            {
                "trace_id": trace_id,
                "spans": len(spans),
                "sessions": sessions,
                "model_input_tokens": tin,
                "model_output_tokens": tout,
                "errors": sum(s.status.code == "STATUS_CODE_ERROR" for s in spans),
                "scopes": sorted({f"{s.scope.name} {s.scope.version}".strip() for s in spans}),
            }
        )
    if fmt is Format.json:
        typer.echo(json.dumps({"traces": summary}, indent=2))
        return
    for info, spans in zip(summary, traces.values(), strict=True):
        session = ", ".join(info["sessions"]) or "none"
        typer.echo(
            f"trace {info['trace_id']}  {info['spans']} span(s)  session: {session}  "
            f"model tokens: {info['model_input_tokens']} in / {info['model_output_tokens']} out"
        )
        typer.echo(f"  scopes: {', '.join(info['scopes'])}")
        for line in _tree(spans):
            typer.echo(line)
        typer.echo("")


@app.command("diagnose")
def diagnose_cmd(
    files: Annotated[list[Path], typer.Argument(help="OTLP/JSON trace files ('-' for stdin).")],
    region: Annotated[
        str | None,
        typer.Option(help="Region for cost estimates when spans carry no cloud.region."),
    ] = None,
    price_table: Annotated[
        str, typer.Option(help="Price table name or path.")
    ] = DEFAULT_PRICE_TABLE,
    fmt: Annotated[Format, typer.Option("--format", help="Output format.")] = Format.text,
    strict: Annotated[
        bool, typer.Option("--strict", help="Exit 1 if any trace failed (outcome 'failed').")
    ] = False,
) -> None:
    """Classify failing traces (failure taxonomy v1) and total Bedrock cost estimates per trace."""
    batch = _load(files)
    try:
        pipeline = Pipeline(
            PipelineConfig(default_region=region, price_table=price_table, redaction=None)
        )
    except PricingError as e:
        _err(f"error: {e}")
        raise typer.Exit(EXIT_INPUT) from e
    rep = Report()
    pipeline.process_batch(batch, rep)
    by_trace = {d.trace_id: d for d in rep.diagnoses}
    rows: list[dict[str, Any]] = []
    for trace_id, spans in batch.traces().items():
        d = by_trace.get(trace_id)
        cost = rep.trace_costs.get(trace_id)
        rows.append(
            {
                "trace_id": trace_id,
                "spans": len(spans),
                "cost_estimate_usd": float(cost) if cost is not None else None,
                "diagnosis": d.to_dict() if d else None,
            }
        )
    notes = [f.to_dict() for f in rep.findings if f.code == "COST-NOT-ESTIMATED"]
    if fmt is Format.json:
        typer.echo(
            json.dumps(
                {
                    "price_table": pipeline.costs.table.id if pipeline.costs else None,
                    "traces": rows,
                    "cost_notes": notes,
                },
                indent=2,
            )
        )
    else:
        for row in rows:
            usd = row["cost_estimate_usd"]
            cost_text = f"${usd:.6f} (estimate)" if usd is not None else "no cost estimate"
            typer.echo(f"trace {row['trace_id']}  {row['spans']} span(s)  {cost_text}")
            d = row["diagnosis"]
            if d is None:
                typer.echo("  no failure")
            else:
                ec = f", error class {d['error_class']}" if d["error_class"] else ""
                typer.echo(
                    f"  {d['outcome'].upper()}: {d['category']} ({d['confidence']} confidence)"
                    f" at {d['span_name']} ({d['span_id']}){ec}"
                )
                for ev in d["evidence"]:
                    mark = "" if ev["explicit"] else " (indirect)"
                    typer.echo(f"    - {ev['category']}: {ev['signal']} [{ev['span_name']}]{mark}")
            typer.echo("")
        for n in notes:
            typer.echo(f"note: {n['message']}")
    if strict and any((r["diagnosis"] or {}).get("outcome") == "failed" for r in rows):
        raise typer.Exit(EXIT_FINDINGS)


@app.command("send")
def send_cmd(
    files: Annotated[list[Path], typer.Argument(help="OTLP/JSON trace files ('-' for stdin).")],
    endpoint: Annotated[
        str,
        typer.Option(help="OTLP/HTTP endpoint; /v1/traces is appended unless present."),
    ] = "http://localhost:4318",
    header: Annotated[
        list[str] | None,
        typer.Option("--header", "-H", help="Request header as 'Name=value'; repeatable."),
    ] = None,
    raw: Annotated[
        bool,
        typer.Option(
            "--raw", help="Send the files unchanged: no normalization, enrichment or redaction."
        ),
    ] = False,
    mapping: Annotated[
        str, typer.Option(help="Mapping profile name or path to a mapping file.")
    ] = DEFAULT_MAPPING,
    content: Annotated[
        Content, typer.Option(help="Content attributes and events: remove (default), mask, keep.")
    ] = Content.remove,
    retime: Annotated[
        bool,
        typer.Option("--retime", help="Shift timestamps so the latest span in each file ends now."),
    ] = False,
    timeout: Annotated[float, typer.Option(help="Seconds to wait for each request.")] = 10.0,
) -> None:
    """Send trace files to a Collector or backend over OTLP/HTTP (JSON encoding).

    By default each file goes through the same pipeline as `normalize` first, so what leaves is
    reconciled and redacted (ADR-0004).
    """
    headers: dict[str, str] = {}
    for h in header or []:
        name, sep, value = h.partition("=")
        if not sep or not name.strip():
            _err(f"error: --header must be 'Name=value': {h!r}")
            raise typer.Exit(EXIT_INPUT)
        headers[name.strip()] = value
    try:
        url = otlp_http.traces_url(endpoint)
        pipeline = (
            None
            if raw
            else Pipeline(
                PipelineConfig(mapping=mapping, redaction=RedactionPolicy(content=content.value))
            )
        )
    except (otlp_http.SendError, MappingError, PricingError) as e:
        _err(f"error: {e}")
        raise typer.Exit(EXIT_INPUT) from e
    total = 0
    for f in files:
        batch = _load([f])
        if pipeline is not None:
            pipeline.process_batch(batch)
        if retime:
            otlp_http.retime(batch)
        try:
            result = otlp_http.send(batch, url, headers=headers, timeout=timeout)
        except otlp_http.SendError as e:
            _err(f"error: {f}: {e}")
            raise typer.Exit(EXIT_FINDINGS) from e
        total += result.spans
        _err(f"{f}: {result.spans} span(s) -> {result.endpoint} (HTTP {result.status})")
    _err(f"sent {total} span(s) from {len(files)} file(s){' unchanged' if raw else ''}")


@app.command("analyze")
def analyze_cmd(
    files: Annotated[list[Path], typer.Argument(help="Completed OTLP/JSON trace files.")],
    fmt: Annotated[Format, typer.Option("--format")] = Format.text,
    strict: Annotated[
        bool, typer.Option("--strict", help="Exit 1 on findings or invalid traces.")
    ] = False,
    annotated_output: Annotated[
        Path | None,
        typer.Option(
            help="Write normalized, redacted OTLP/JSON with root anomaly flags for sampling."
        ),
    ] = None,
    repeat_threshold: Annotated[int, typer.Option(min=2)] = 3,
    retry_threshold: Annotated[int, typer.Option(min=2)] = 3,
    tool_call_threshold: Annotated[int, typer.Option(min=2)] = 10,
    tools_per_model_threshold: Annotated[float, typer.Option(min=0.001)] = 5.0,
    fan_out_threshold: Annotated[int, typer.Option(min=2)] = 8,
    slow_span_ms: Annotated[float, typer.Option(min=0.001)] = 30_000,
) -> None:
    """Analyze behavior, reconstruct dependencies and profile concurrent work without content."""
    try:
        options = BehaviorOptions(
            repeat_threshold=repeat_threshold,
            retry_threshold=retry_threshold,
            tool_call_threshold=tool_call_threshold,
            tools_per_model_threshold=tools_per_model_threshold,
            fan_out_threshold=fan_out_threshold,
            slow_span_ms=slow_span_ms,
        )
    except ValueError as e:
        _err(f"error: {e}")
        raise typer.Exit(EXIT_INPUT) from e
    batch = _load(files)
    report = analyze_behavior(batch, options)
    if annotated_output is not None:
        Pipeline().process_batch(batch)
        annotate_behavior(batch, options)
        try:
            annotated_output.write_text(otlp_json.dumps(batch), encoding="utf-8")
        except OSError as e:
            _err(f"error: annotated output: {e}")
            raise typer.Exit(EXIT_INPUT) from e
    if fmt is Format.json:
        typer.echo(json.dumps(report, indent=2))
    else:
        for row in report["traces"]:
            p = row["profile"]
            typer.echo(
                f"trace {row['trace_id']}  {row['graph']['span_count']} span(s)  "
                f"wall {p['wall_ns'] / 1e6:.2f} ms  "
                f"active {p['active_ns'] / 1e6:.2f} ms  "
                f"peak concurrency {p['peak_concurrency']}"
            )
            if not row["rules_evaluated"]:
                typer.echo("  invalid structure/timestamps: behavioral rules skipped")
            if row["graph"]["missing_parent_span_ids"]:
                typer.echo("  missing parents: trace may be partial or have remote parents")
            for finding in row["findings"]:
                typer.echo(f"  {finding['code']} ({finding['span_id']})")
    if strict and any(r["findings"] or not r["rules_evaluated"] for r in report["traces"]):
        raise typer.Exit(EXIT_FINDINGS)


@app.command("compare")
def compare_cmd(
    files: Annotated[list[Path], typer.Argument(help="Completed OTLP/JSON request traces.")],
    experiment: Annotated[Path, typer.Option(help="Experiment metadata JSON (experiment@1).")],
    fmt: Annotated[Format, typer.Option("--format")] = Format.text,
    strict: Annotated[
        bool, typer.Option("--strict", help="Exit 1 on degradation or missing evidence.")
    ] = False,
    min_samples: Annotated[int, typer.Option(min=1, max=1_000_000)] = 3,
    recovery_consecutive: Annotated[int, typer.Option(min=1, max=1_000_000)] = 3,
    latency_tolerance_pct: Annotated[float, typer.Option(min=0, max=100)] = 20.0,
    failure_tolerance_pp: Annotated[float, typer.Option(min=0, max=100)] = 0.0,
    annotated_output: Annotated[
        Path | None,
        typer.Option(help="Write normalized, redacted OTLP with experiment attributes."),
    ] = None,
) -> None:
    """Compare baseline and fault windows and report sampled recovery; never execute faults."""
    from pydantic import ValidationError

    from agentic_observability_aws.reliability.resilience import (
        Experiment,
        ResilienceOptions,
        annotate_experiment,
        compare_experiment,
    )

    try:
        metadata = Experiment.model_validate_json(experiment.read_text(encoding="utf-8"))
        options = ResilienceOptions(
            min_samples, recovery_consecutive, latency_tolerance_pct, failure_tolerance_pp
        )
    except (OSError, ValueError, ValidationError) as e:
        # ValidationError can include raw metadata values; do not echo arbitrary input.
        _err("error: invalid experiment metadata or comparison options")
        raise typer.Exit(EXIT_INPUT) from e
    batch = _load(files)
    report = compare_experiment(batch, metadata, options)
    if annotated_output is not None:
        annotate_experiment(batch, metadata)
        Pipeline().process_batch(batch)
        try:
            annotated_output.write_text(otlp_json.dumps(batch), encoding="utf-8")
        except OSError as e:
            _err("error: cannot write annotated output")
            raise typer.Exit(EXIT_INPUT) from e
    if fmt is Format.json:
        typer.echo(json.dumps(report, indent=2, allow_nan=False))
    else:
        typer.echo(f"experiment {metadata.id} ({metadata.tool}, {metadata.fault})")
        for phase, summary in report["phases"].items():
            typer.echo(
                f"  {phase}: {summary['requests']} requests, "
                f"{summary['failed']} failed, {summary['unknown']} unknown, "
                f"p95 {summary['latency_p95_ms']} ms"
            )
        typer.echo(
            f"  comparison: {report['comparison']['status']}; "
            f"degraded: {report['comparison']['degraded']}"
        )
        typer.echo(
            f"  recovery: {report['recovery']['status']}; "
            f"time: {report['recovery']['time_to_recovery_ms']} ms"
        )
        typer.echo(f"  excluded traces: {sum(report['excluded_traces'].values())}")
    if strict and (
        report["comparison"]["status"] != "compared"
        or report["comparison"]["degraded"]
        or report["excluded_traces"]
    ):
        raise typer.Exit(EXIT_FINDINGS)
