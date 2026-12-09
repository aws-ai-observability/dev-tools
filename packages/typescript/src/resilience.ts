/** Offline chaos correlation and sampled resilience metrics (ADR-0010). */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { Ajv2020 } from "ajv/dist/2020.js";
import { reconstructTrace } from "./behavior.js";
import { traces, type Span, type TraceBatch } from "./model.js";
import { specificationsDir } from "./specs.js";

export const EXPERIMENT_PREFIX = "agentic_observability_aws.experiment.";
const PHASES = ["baseline", "experiment", "recovery"] as const;
type Phase = typeof PHASES[number];
export interface ExperimentWindow { start_unix_nano: string; end_unix_nano: string }
export interface Experiment {
  schema_version: "1.0";
  id: string;
  tool: "mock" | "aws-fis" | "chaos-toolkit" | "other";
  fault: "latency" | "timeout" | "throttling" | "tool_error" | "unavailable" |
    "retrieval_empty" | "guardrail_blocked" | "other";
  service_name: string;
  baseline: ExperimentWindow;
  experiment: ExperimentWindow;
  recovery: ExperimentWindow;
}
export interface ResilienceOptions {
  min_samples: number;
  recovery_consecutive: number;
  latency_tolerance_pct: number;
  failure_tolerance_pp: number;
}
export const DEFAULT_RESILIENCE_OPTIONS: Readonly<ResilienceOptions> = Object.freeze({
  min_samples: 3, recovery_consecutive: 3, latency_tolerance_pct: 20, failure_tolerance_pp: 0,
});
let validator: ReturnType<Ajv2020["compile"]> | undefined;
export function parseExperiment(data: unknown): Experiment {
  if (!validator) validator = new Ajv2020({ strict: false }).compile(
    JSON.parse(readFileSync(join(specificationsDir(), "telemetry-schemas/experiment.schema.json"), "utf8")),
  );
  if (!validator(data)) throw new Error("invalid experiment metadata");
  const e = data as Experiment;
  if ([e.id, e.service_name, ...PHASES.flatMap((p) =>
    [e[p].start_unix_nano, e[p].end_unix_nano])].some((s) => s.trim() !== s)) {
    throw new Error("invalid experiment metadata whitespace");
  }
  for (const phase of PHASES) {
    const w = e[phase];
    if (!(0n < BigInt(w.start_unix_nano) && BigInt(w.start_unix_nano) < BigInt(w.end_unix_nano) &&
      BigInt(w.end_unix_nano) <= 2n ** 64n - 1n)) throw new Error("invalid experiment window");
  }
  if (BigInt(e.baseline.end_unix_nano) > BigInt(e.experiment.start_unix_nano) ||
    BigInt(e.experiment.end_unix_nano) > BigInt(e.recovery.start_unix_nano)) {
    throw new Error("experiment windows must be ordered without overlap");
  }
  return e;
}
function optionsOf(options: Partial<ResilienceOptions>): ResilienceOptions {
  const o = { ...DEFAULT_RESILIENCE_OPTIONS, ...options };
  for (const key of Object.keys(o)) {
    if (!(key in DEFAULT_RESILIENCE_OPTIONS)) throw new Error("unknown resilience option");
  }
  for (const value of [o.min_samples, o.recovery_consecutive]) {
    if (typeof value !== "number" || !Number.isInteger(value) || value < 1 || value > 1_000_000) {
      throw new Error("sample thresholds must be integers from 1 to 1000000");
    }
  }
  for (const value of [o.latency_tolerance_pct, o.failure_tolerance_pp]) {
    if (typeof value !== "number" || !Number.isFinite(value) || value < 0 || value > 100) {
      throw new Error("tolerances must be finite numbers from 0 to 100");
    }
  }
  return o;
}
function select(batch: TraceBatch, e: Experiment) {
  const groups: Record<Phase, Span[]> = { baseline: [], experiment: [], recovery: [] };
  const excluded: Record<string, number> = {};
  const selected: { spans: Span[]; phase: Phase }[] = [];
  const skip = (reason: string) => { excluded[reason] = (excluded[reason] ?? 0) + 1; };
  for (const spans of traces(batch).values()) {
    const roots = spans.filter((s) => !s.parentSpanId);
    if (roots.length !== 1) { skip("root_count"); continue; }
    const root = roots[0]!;
    if (root.resource.attributes["service.name"] !== e.service_name) {
      skip("service_mismatch"); continue;
    }
    const graph = reconstructTrace(spans);
    if (!graph.structure_valid || graph.missing_parent_span_ids.length ||
      graph.outside_parent_span_ids.length || spans.some((s) =>
        s.traceId.length !== 32 || !/^[0-9a-f]{32}$/.test(s.traceId) || s.traceId === "0".repeat(32) ||
        s.spanId.length !== 16 || !/^[0-9a-f]{16}$/.test(s.spanId) || s.spanId === "0".repeat(16)) || spans.some((s) =>
        typeof s.startTimeUnixNano !== "bigint" || typeof s.endTimeUnixNano !== "bigint" ||
        s.startTimeUnixNano <= 0n || s.startTimeUnixNano > s.endTimeUnixNano ||
        s.endTimeUnixNano > 2n ** 64n - 1n)) {
      skip("invalid_trace"); continue;
    }
    const phase = PHASES.find((p) => BigInt(e[p].start_unix_nano) <= root.startTimeUnixNano &&
      root.startTimeUnixNano < BigInt(e[p].end_unix_nano) &&
      root.endTimeUnixNano <= BigInt(e[p].end_unix_nano));
    if (!phase) { skip("outside_windows"); continue; }
    const expected = { id: e.id, tool: e.tool, fault: e.fault, phase, schema_version: "1.0" };
    if (spans.some((s) => Object.entries(expected).some(([key, value]) =>
      EXPERIMENT_PREFIX + key in s.attributes && s.attributes[EXPERIMENT_PREFIX + key] !== value))) {
      skip("annotation_conflict"); continue;
    }
    groups[phase].push(root);
    selected.push({ spans, phase });
  }
  return { groups, excluded, selected };
}
/** Explicit annotation only. Conflicts are excluded; no payloads are copied. */
export function annotateExperiment(batch: TraceBatch, experiment: Experiment) {
  const e = parseExperiment(experiment);
  const { excluded, selected } = select(batch, e);
  for (const { spans, phase } of selected) for (const s of spans) {
    for (const [key, value] of Object.entries({
      schema_version: "1.0", id: e.id, tool: e.tool, fault: e.fault, phase,
    })) s.attributes[EXPERIMENT_PREFIX + key] = value;
  }
  return { annotated_traces: selected.length, excluded_traces: excluded };
}
function summary(roots: Span[]) {
  const durations = roots.map((s) => Number(s.endTimeUnixNano - s.startTimeUnixNano) / 1e6)
    .sort((a, b) => a - b);
  const succeeded = roots.filter((s) => s.status.code === "STATUS_CODE_OK").length;
  const failed = roots.filter((s) => s.status.code === "STATUS_CODE_ERROR").length;
  return {
    requests: roots.length, succeeded, failed, unknown: roots.length - succeeded - failed,
    failure_rate: succeeded + failed ? failed / (succeeded + failed) : null,
    latency_p50_ms: durations.length ? durations[Math.ceil(roots.length * .5) - 1]! : null,
    latency_p95_ms: durations.length ? durations[Math.ceil(roots.length * .95) - 1]! : null,
  };
}
/** Pure comparison of completed requests. UNSET outcomes remain unknown. */
export function compareExperiment(
  batch: TraceBatch, experiment: Experiment, options: Partial<ResilienceOptions> = {},
) {
  const e = parseExperiment(experiment), o = optionsOf(options);
  const { groups, excluded } = select(batch, e);
  const phases = { baseline: summary(groups.baseline), experiment: summary(groups.experiment),
    recovery: summary(groups.recovery) };
  const b = phases.baseline, f = phases.experiment;
  const ready = [b, f].every((s) => s.requests >= o.min_samples && s.unknown === 0);
  let latencyPct: number | null = null, failurePp: number | null = null;
  let degraded: boolean | null = null;
  if (ready) {
    latencyPct = b.latency_p95_ms ? (f.latency_p95_ms! / b.latency_p95_ms - 1) * 100 :
      (f.latency_p95_ms === 0 ? 0 : null);
    failurePp = (f.failure_rate! - b.failure_rate!) * 100;
    degraded = f.latency_p95_ms! > b.latency_p95_ms! * (1 + o.latency_tolerance_pct / 100) ||
      failurePp > o.failure_tolerance_pp;
  }
  let recoveryStatus = "insufficient_data", recoveryTime: number | null = null, stableSamples = 0;
  if (ready) {
    recoveryStatus = degraded ? "not_observed" : "not_needed";
    if (degraded) {
      const ordered = [...groups.recovery].sort((a, b) => {
        for (const [x, y] of [[a.endTimeUnixNano, b.endTimeUnixNano],
          [a.startTimeUnixNano, b.startTimeUnixNano]]) {
          if (x !== y) return x! < y! ? -1 : 1;
        }
        return a.traceId < b.traceId ? -1 : a.traceId > b.traceId ? 1 :
          a.spanId < b.spanId ? -1 : a.spanId > b.spanId ? 1 : 0;
      });
      let run: Span[] = [];
      const limit = b.latency_p95_ms! * (1 + o.latency_tolerance_pct / 100);
      const byEnd = new Map<bigint, Span[]>();
      for (const s of ordered) {
        const same = byEnd.get(s.endTimeUnixNano) ?? [];
        same.push(s); byEnd.set(s.endTimeUnixNano, same);
      }
      for (const sameEnd of byEnd.values()) {
        if (sameEnd.every((s) => s.status.code === "STATUS_CODE_OK" &&
          Number(s.endTimeUnixNano - s.startTimeUnixNano) / 1e6 <= limit)) run.push(...sameEnd);
        else run = [];
      }
      stableSamples = run.length;
      if (stableSamples >= o.recovery_consecutive) {
        recoveryStatus = "recovered";
        recoveryTime = Number(run[0]!.endTimeUnixNano - BigInt(e.experiment.end_unix_nano)) / 1e6;
      } else if (ordered.length < o.recovery_consecutive) recoveryStatus = "insufficient_data";
    }
  }
  return {
    schema_version: "1.0", experiment: { id: e.id, tool: e.tool, fault: e.fault },
    options: o, phases, excluded_traces: excluded,
    comparison: { status: ready ? "compared" : "insufficient_data",
      latency_p95_change_pct: latencyPct, failure_rate_change_pp: failurePp, degraded },
    recovery: { status: recoveryStatus, time_to_recovery_ms: recoveryTime, stable_samples: stableSamples },
  };
}
