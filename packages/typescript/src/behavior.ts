/** Completed-trace analysis; report fields match Python's content-free v0.4 schema. */
import {
  type Span,
  type TraceBatch,
  operation,
  traces,
  spansOf,
} from "./model.js";
import { fingerprint } from "./enrich.js";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { parse } from "yaml";
import { specificationsDir } from "./specs.js";

interface ErrorRule {
  types?: string[];
  http_status?: number[];
  finish_reasons?: string[];
}
let errorRules: Record<string, ErrorRule> | undefined;
const strings = (value: unknown): string[] =>
  typeof value === "string"
    ? [value]
    : Array.isArray(value)
      ? value.filter((v): v is string => typeof v === "string")
      : [];
function isTimeout(s: Span): boolean {
  errorRules ??= (
    parse(
      readFileSync(
        join(specificationsDir(), "reliability-models", "error-classes@1.yaml"),
        "utf8",
      ),
    ) as { classes: Record<string, ErrorRule> }
  ).classes;
  const reasons = strings(s.attributes["gen_ai.response.finish_reasons"]);
  if (
    s.attributes["agentic_observability_aws.bedrock.guardrail.intervened"] ===
      true ||
    reasons.some((r) =>
      errorRules!.guardrail_blocked?.finish_reasons?.includes(r),
    )
  )
    return false;
  if (s.status.code !== "STATUS_CODE_ERROR") return false;
  const names = [
    ...strings(s.attributes["error.type"]),
    ...s.events
      .filter((e) => e.name === "exception")
      .flatMap((e) => strings(e.attributes["exception.type"])),
  ].flatMap((n) => [n, n.split(".").at(-1)!]);
  for (const [name, rule] of Object.entries(errorRules))
    if (names.some((n) => rule.types?.includes(n))) return name === "timeout";
  for (const key of ["http.response.status_code", "http.status_code"]) {
    const value = s.attributes[key];
    if (
      (typeof value === "number" && Number.isInteger(value)) ||
      (typeof value === "string" && /^\d+$/.test(value)) ||
      typeof value === "bigint"
    ) {
      const status = Number(value);
      for (const [name, rule] of Object.entries(errorRules))
        if (rule.http_status?.includes(status)) return name === "timeout";
      break;
    }
  }
  return false;
}

export interface BehaviorOptions {
  repeat_threshold: number;
  retry_threshold: number;
  tool_call_threshold: number;
  tools_per_model_threshold: number;
  fan_out_threshold: number;
  slow_span_ms: number;
}
export const DEFAULT_BEHAVIOR_OPTIONS: Readonly<BehaviorOptions> =
  Object.freeze({
    repeat_threshold: 3,
    retry_threshold: 3,
    tool_call_threshold: 10,
    tools_per_model_threshold: 5,
    fan_out_threshold: 8,
    slow_span_ms: 30_000,
  });
export const BEHAVIOR_FLAG = "agentic_observability_aws.behavior.anomaly";
const models = new Set(["chat", "text_completion", "generate_content"]);
const cmp = (a: string, b: string): number => (a < b ? -1 : a > b ? 1 : 0);
const ordered = (spans: Span[]): Span[] =>
  [...spans].sort((a, b) =>
    a.startTimeUnixNano === b.startTimeUnixNano
      ? cmp(a.spanId, b.spanId)
      : a.startTimeUnixNano < b.startTimeUnixNano
        ? -1
        : 1,
  );
const validTime = (s: Span): boolean =>
  0n < s.startTimeUnixNano && s.startTimeUnixNano <= s.endTimeUnixNano;
const min = (a: bigint, b: bigint): bigint => (a < b ? a : b);
const max = (a: bigint, b: bigint): bigint => (a > b ? a : b);
type Interval = [bigint, bigint];
function union(intervals: Interval[]): bigint {
  let total = 0n,
    end = 0n;
  for (const [a, b] of [...intervals].sort((x, y) =>
    x[0] < y[0] ? -1 : x[0] > y[0] ? 1 : 0,
  )) {
    if (b > a) {
      total += max(0n, b - max(a, end));
      end = max(end, b);
    }
  }
  return total;
}
function peak(intervals: Interval[]): number {
  const events = intervals
    .filter(([a, b]) => b > a)
    .flatMap(([a, b]): [bigint, number][] => [
      [a, 1],
      [b, -1],
    ])
    .sort((x, y) => (x[0] === y[0] ? x[1] - y[1] : x[0] < y[0] ? -1 : 1));
  let active = 0,
    result = 0;
  for (const [, delta] of events) {
    active += delta;
    result = Math.max(active, result);
  }
  return result;
}
/** Nanosecond durations are numbers; absolute OTLP timestamps remain bigint internally. */
export function profileTrace(spans: Span[]) {
  const valid = spans.filter(validTime),
    children = new Map<string, Span[]>();
  for (const s of valid)
    if (s.parentSpanId) {
      const list = children.get(s.parentSpanId) ?? [];
      list.push(s);
      children.set(s.parentSpanId, list);
    }
  let origin = valid[0]?.startTimeUnixNano ?? 0n,
    end = origin;
  for (const s of valid) {
    origin = min(origin, s.startTimeUnixNano);
    end = max(end, s.endTimeUnixNano);
  }
  const intervals: Interval[] = valid
    .filter((s) => !children.has(s.spanId))
    .map((s) => [s.startTimeUnixNano, s.endTimeUnixNano]);
  const active = union(intervals),
    wall = end - origin;
  return {
    wall_ns: Number(wall),
    work_ns: Number(intervals.reduce((n, [a, b]) => n + b - a, 0n)),
    active_ns: Number(active),
    uncovered_ns: Number(wall - active),
    peak_concurrency: peak(intervals),
    invalid_time_span_ids: spans
      .filter((s) => !validTime(s))
      .map((s) => s.spanId)
      .sort(),
    timeline: ordered(valid).map((s) => {
      const a = s.startTimeUnixNano,
        b = s.endTimeUnixNano;
      const covered = union(
        (children.get(s.spanId) ?? []).map((c) => [
          max(a, c.startTimeUnixNano),
          min(b, c.endTimeUnixNano),
        ]),
      );
      return {
        span_id: s.spanId,
        start_offset_ns: Number(a - origin),
        duration_ns: Number(b - a),
        self_ns: Number(b - a - covered),
      };
    }),
  };
}
export function reconstructTrace(spans: Span[]) {
  const counts = new Map<string, number>(),
    byId = new Map(spans.map((s) => [s.spanId, s]));
  for (const s of spans) counts.set(s.spanId, (counts.get(s.spanId) ?? 0) + 1);
  const cycles = new Map<string, string[]>(),
    visited = new Set<string>();
  for (const sid of [...byId.keys()].sort()) {
    const path = new Map<string, number>();
    let cur = sid;
    while (byId.has(cur) && !visited.has(cur) && !path.has(cur)) {
      path.set(cur, path.size);
      cur = byId.get(cur)!.parentSpanId;
    }
    if (path.has(cur)) {
      const cycle = [...path.keys()].slice(path.get(cur)!).sort();
      cycles.set(cycle.join(","), cycle);
    }
    for (const key of path.keys()) visited.add(key);
  }
  const duplicates = [...counts]
    .filter(([, n]) => n > 1)
    .map(([sid]) => sid)
    .sort();
  const edges = (values: string[][]): string[][] =>
    values.sort((a, b) => cmp(a.join(","), b.join(",")));
  return {
    span_count: spans.length,
    roots: spans
      .filter((s) => !s.parentSpanId)
      .map((s) => s.spanId)
      .sort(),
    missing_parent_span_ids: spans
      .filter((s) => s.parentSpanId && !byId.has(s.parentSpanId))
      .map((s) => s.spanId)
      .sort(),
    duplicate_span_ids: duplicates,
    cycles: edges([...cycles.values()]),
    structure_valid: !duplicates.length && !cycles.size,
    parent_edges: edges(
      spans
        .filter((s) => byId.has(s.parentSpanId))
        .map((s) => [s.parentSpanId, s.spanId]),
    ),
    links: edges(
      spans.flatMap((s) => s.links.map((l) => [s.spanId, l.traceId, l.spanId])),
    ),
    outside_parent_span_ids: spans
      .filter((s) => {
        const p = byId.get(s.parentSpanId);
        return (
          p &&
          (s.startTimeUnixNano < p.startTimeUnixNano ||
            s.endTimeUnixNano > p.endTimeUnixNano)
        );
      })
      .map((s) => s.spanId)
      .sort(),
  };
}
interface BehaviorFinding {
  code: string;
  severity: "warning";
  check: "behavior";
  source: string;
  message: string;
  trace_id: string;
  span_id: string;
  context: Record<string, unknown>;
}
function finding(
  code: string,
  s: Span,
  context: Record<string, unknown>,
): BehaviorFinding {
  return {
    code,
    severity: "warning",
    check: "behavior",
    source: "agentic-observability-aws",
    message:
      "Observed pattern exceeded the configured threshold; review the completed trace.",
    trace_id: s.traceId,
    span_id: s.spanId,
    context,
  };
}
function rules(spans: Span[], opts: BehaviorOptions): BehaviorFinding[] {
  const out: BehaviorFinding[] = [],
    groups = new Map<string, Span[]>();
  const byId = new Map(spans.map((s) => [s.spanId, s])),
    ancestors = new Map<string, string | undefined>();
  function scope(s: Span): string {
    let cur = s.parentSpanId;
    const path: string[] = [];
    while (byId.has(cur) && !ancestors.has(cur)) {
      if (operation(byId.get(cur)!) === "invoke_agent") {
        ancestors.set(cur, cur);
        break;
      }
      path.push(cur);
      cur = byId.get(cur)!.parentSpanId;
    }
    const agent = ancestors.get(cur);
    for (const id of path) ancestors.set(id, agent);
    return agent || s.parentSpanId;
  }
  for (const s of ordered(spans)) {
    const key = scope(s),
      group = groups.get(key) ?? [];
    group.push(s);
    groups.set(key, group);
    if (isTimeout(s))
      out.push(finding("BEHAVIOR-TIMEOUT", s, { evidence: "error_class" }));
    if (
      validTime(s) &&
      Number(s.endTimeUnixNano - s.startTimeUnixNano) / 1e6 >= opts.slow_span_ms
    )
      out.push(
        finding("BEHAVIOR-SLOW-SPAN", s, { threshold_ms: opts.slow_span_ms }),
      );
  }
  for (const group of groups.values()) {
    const tools = group.filter((s) => operation(s) === "execute_tool");
    const signatures = tools.map((s) =>
      JSON.stringify([
        s.attributes["gen_ai.tool.name"],
        fingerprint(s) ?? s.spanId,
      ]),
    );
    const sequential = new Array<number>(tools.length).fill(1);
    for (let i = tools.length - 2; i >= 0; i--) {
      if (tools[i]!.endTimeUnixNano <= tools[i + 1]!.startTimeUnixNano)
        sequential[i] = sequential[i + 1]! + 1;
    }
    let found = false;
    for (let period = 1; period <= 4 && !found; period++) {
      const repeats = new Array<number>(tools.length + period).fill(1);
      for (let i = tools.length - 2 * period; i >= 0; i--) {
        if (
          JSON.stringify(signatures.slice(i, i + period)) ===
          JSON.stringify(signatures.slice(i + period, i + 2 * period))
        )
          repeats[i] = repeats[i + period]! + 1;
      }
      for (
        let start = 0;
        start <= tools.length - period * opts.repeat_threshold;
        start++
      ) {
        if (
          tools
            .slice(start, start + period)
            .some(
              (s) =>
                typeof s.attributes["gen_ai.tool.name"] !== "string" ||
                !s.attributes["gen_ai.tool.name"],
            )
        )
          continue;
        const n = Math.min(
          repeats[start]!,
          Math.floor(sequential[start]! / period),
        );
        if (n < opts.repeat_threshold) continue;
        const run = tools.slice(start, start + n * period);
        out.push(
          finding("BEHAVIOR-TOOL-LOOP", run[0]!, {
            period,
            repetitions: n,
            span_ids: run.map((s) => s.spanId),
          }),
        );
        if (period === 1)
          out.push(
            finding("BEHAVIOR-STAGNATION", run[0]!, {
              repeated_calls: n,
              evidence: "unchanged_tool_arguments",
            }),
          );
        found = true;
        break;
      }
    }
    const attempts = new Map<string, Span[]>();
    for (const s of group) {
      const op = operation(s) ?? "";
      let target: unknown, digest: string;
      if (models.has(op)) {
        target = s.attributes["gen_ai.request.model"];
        digest = "model";
      } else if (op === "execute_tool") {
        target = s.attributes["gen_ai.tool.name"];
        digest = fingerprint(s) ?? s.spanId;
      } else continue;
      if (typeof target !== "string" || !target) continue;
      const key = JSON.stringify([op, target, digest]),
        seq = attempts.get(key) ?? [];
      seq.push(s);
      attempts.set(key, seq);
    }
    const emitRetry = (run: Span[]): void => {
      if (run.length >= opts.retry_threshold)
        out.push(
          finding("BEHAVIOR-RETRY-AMPLIFICATION", run[0]!, {
            attempts: run.length,
            span_ids: run.map((s) => s.spanId),
          }),
        );
    };
    for (const seq of attempts.values()) {
      let run = [seq[0]!];
      for (const s of seq.slice(1)) {
        const prev = run[run.length - 1]!;
        if (
          prev.status.code === "STATUS_CODE_ERROR" &&
          validTime(prev) &&
          validTime(s) &&
          prev.endTimeUnixNano <= s.startTimeUnixNano
        )
          run.push(s);
        else {
          emitRetry(run);
          run = [s];
        }
      }
      emitRetry(run);
    }
    const modelCount = group.filter((s) =>
      models.has(operation(s) ?? ""),
    ).length;
    if (
      tools.length >= opts.tool_call_threshold &&
      modelCount > 0 &&
      tools.length / modelCount >= opts.tools_per_model_threshold
    )
      out.push(
        finding("BEHAVIOR-TOOL-AMPLIFICATION", tools[0]!, {
          tool_calls: tools.length,
          model_calls: modelCount,
        }),
      );
    const work = group.filter(
      (s) =>
        models.has(operation(s) ?? "") ||
        ["execute_tool", "invoke_agent"].includes(operation(s) ?? ""),
    );
    const maximum = peak(
      work
        .filter(validTime)
        .map((s) => [s.startTimeUnixNano, s.endTimeUnixNano]),
    );
    if (maximum >= opts.fan_out_threshold)
      out.push(
        finding("BEHAVIOR-FAN-OUT", work[0]!, { peak_concurrency: maximum }),
      );
  }
  return out.sort(
    (a, b) =>
      cmp(a.code, b.code) ||
      cmp(a.trace_id, b.trace_id) ||
      cmp(a.span_id, b.span_id),
  );
}
export function analyzeBehavior(
  batch: TraceBatch,
  options: Partial<BehaviorOptions> = {},
) {
  const opts = { ...DEFAULT_BEHAVIOR_OPTIONS, ...options };
  for (const key of [
    "repeat_threshold",
    "retry_threshold",
    "tool_call_threshold",
    "fan_out_threshold",
  ] as const)
    if (!Number.isInteger(opts[key]) || opts[key] < 2)
      throw new Error(`${key} must be an integer >= 2`);
  for (const key of ["tools_per_model_threshold", "slow_span_ms"] as const)
    if (!Number.isFinite(opts[key]) || opts[key] <= 0)
      throw new Error(`${key} must be finite and > 0`);
  return {
    schema_version: "1.0",
    options: opts,
    traces: [...traces(batch)]
      .sort(([a], [b]) => cmp(a, b))
      .map(([traceId, spans]) => {
        const graph = reconstructTrace(spans),
          profile = profileTrace(spans),
          evaluated =
            graph.structure_valid && !profile.invalid_time_span_ids.length;
        return {
          trace_id: traceId,
          graph,
          profile,
          rules_evaluated: evaluated,
          findings: evaluated ? rules(spans, opts) : [],
        };
      }),
  };
}
/** Explicit opt-in, after trace assembly; streaming batches are not completed traces. */
export function annotateBehavior(
  batch: TraceBatch,
  options: Partial<BehaviorOptions> = {},
) {
  const report = analyzeBehavior(batch, options),
    flagged = new Set(
      report.traces.filter((r) => r.findings.length).map((r) => r.trace_id),
    );
  for (const s of spansOf(batch))
    if (!s.parentSpanId) s.attributes[BEHAVIOR_FLAG] = flagged.has(s.traceId);
  return report;
}
