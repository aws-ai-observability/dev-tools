/** Explicit outcome SLIs. Count complete, unsampled executions exactly once (ADR-0011). */
import type { Meter } from "@opentelemetry/api";
import { spansOf, type TraceBatch } from "./model.js";

export interface ReliabilityConfig {
  name: string;
  sli: "agent.task.success_rate" | "agent.tool.success_rate" | "agent.execution.duration";
  service_name: string;
  agent_name: string;
  environment: string;
  namespace: string;
  target: number;
  window_days: number;
  period_seconds: number;
  threshold_ms: number | null;
  min_samples: number;
  burn_rate_windows_minutes: number[];
}

export function parseReliabilityConfig(value: unknown): ReliabilityConfig {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("invalid reliability config");
  const c = { namespace: "AgenticObservability", target: 0.99, window_days: 30,
    period_seconds: 60, threshold_ms: null, min_samples: 20,
    burn_rate_windows_minutes: [60], ...value } as ReliabilityConfig;
  const keys = ["name", "sli", "service_name", "agent_name", "environment", "namespace", "target",
    "window_days", "period_seconds", "threshold_ms", "min_samples", "burn_rate_windows_minutes"];
  if (Object.keys(c).some(k => !keys.includes(k))) throw new Error("unknown reliability config key");
  for (const k of ["name", "service_name", "agent_name", "environment", "namespace"] as const) {
    if (typeof c[k] !== "string" || !c[k].length || c[k].length > (k === "namespace" ? 255 : 128))
      throw new Error("invalid reliability scope");
  }
  if (!/^[A-Za-z0-9][-._ A-Za-z0-9]*[A-Za-z0-9]$/.test(c.name) || c.namespace.startsWith(":"))
    throw new Error("invalid SLO name or namespace");
  if (!["agent.task.success_rate", "agent.tool.success_rate", "agent.execution.duration"].includes(c.sli))
    throw new Error("invalid SLI");
  if (!Number.isFinite(c.target) || c.target <= 0 || c.target > 1) throw new Error("invalid target");
  for (const [v, min, max] of [[c.window_days, 1, 30], [c.period_seconds, 60, 3600], [c.min_samples, 1, Number.MAX_SAFE_INTEGER]]) {
    if (!Number.isInteger(v) || v! < min! || v! > max!) throw new Error("invalid integer config");
  }
  if (c.period_seconds % 60) throw new Error("period must be a multiple of 60");
  if ((c.sli === "agent.execution.duration") !== (c.threshold_ms !== null) ||
    (c.threshold_ms !== null && (!Number.isInteger(c.threshold_ms) || c.threshold_ms <= 0 || c.threshold_ms > 1_000_000_000)))
    throw new Error("threshold_ms required only for duration");
  const w = c.burn_rate_windows_minutes;
  if (!Array.isArray(w) || w.length > 10 || new Set(w).size !== w.length ||
    w.some(n => !Number.isInteger(n) || n < 1 || n > Math.min(10080, c.window_days * 1440))) throw new Error("invalid burn windows");
  return c;
}

function dimensions(c: ReliabilityConfig): Record<string, string> {
  return { "service.name": c.service_name, "gen_ai.agent.name": c.agent_name,
    "deployment.environment.name": c.environment };
}
function prefix(c: ReliabilityConfig): string {
  return c.sli === "agent.execution.duration" ? `agent.execution.duration.le_${c.threshold_ms}ms` : c.sli.replace(".success_rate", "");
}

export function sliCounters(batch: TraceBatch, config: ReliabilityConfig) {
  const c = parseReliabilityConfig(config);
  let good = 0, total = 0, unknown = 0;
  const seen = new Set<string>();
  for (const s of spansOf(batch)) {
    const id = `${s.traceId}:${s.spanId}`;
    if (seen.has(id)) throw new Error("duplicate span identity");
    seen.add(id);
    if (Object.entries(dimensions(c)).some(([k, v]) =>
      (k === "gen_ai.agent.name" ? s.attributes : s.resource.attributes)[k] !== v)) continue;
    const tool = c.sli === "agent.tool.success_rate";
    if (tool ? s.attributes["gen_ai.operation.name"] !== "execute_tool" : !!s.parentSpanId) continue;
    total++;
    if (s.startTimeUnixNano <= 0n || s.endTimeUnixNano < s.startTimeUnixNano) { unknown++; continue; }
    const outcome = c.sli === "agent.execution.duration"
      ? Number(s.endTimeUnixNano - s.startTimeUnixNano) / 1e6 <= c.threshold_ms!
      : s.attributes[tool ? "aoa.tool.success" : "aoa.task.success"];
    if (typeof outcome !== "boolean") { unknown++; continue; }
    if (outcome) good++;
  }
  return { schema_version: "1.0", sli: c.sli, metric_prefix: prefix(c), dimensions: dimensions(c), good, total, unknown };
}

export function evaluateGate(batch: TraceBatch, config: ReliabilityConfig) {
  const c = parseReliabilityConfig(config), counts = sliCounters(batch, c);
  const rate = counts.total ? counts.good / counts.total : null;
  return { ...counts, status: counts.total < c.min_samples || counts.unknown > 0 ? "insufficient_data"
    : rate! >= c.target ? "pass" : "fail", success_rate: rate, target: c.target, min_samples: c.min_samples,
    allowed_bad_requests: counts.total * (1 - c.target), observed_bad_requests: counts.total - counts.good };
}

export function emitSliCounters(batch: TraceBatch, config: ReliabilityConfig, meter: Meter) {
  const counts = sliCounters(batch, config);
  for (const suffix of ["good", "total", "unknown"] as const)
    meter.createCounter(`${counts.metric_prefix}.${suffix}`, { unit: "{request}" }).add(counts[suffix], counts.dimensions);
  return counts;
}

export function applicationSignalsSlo(config: ReliabilityConfig) {
  const c = parseReliabilityConfig(config);
  const query = (suffix: string) => [{ Id: suffix, MetricStat: { Metric: { Namespace: c.namespace,
    MetricName: `${prefix(c)}.${suffix}`, Dimensions: Object.entries(dimensions(c)).map(([Name, Value]) => ({Name, Value})) },
    Period: c.period_seconds, Stat: "Sum" }, ReturnData: true }];
  return { Name: c.name, RequestBasedSliConfig: { RequestBasedSliMetricConfig: {
    TotalRequestCountMetric: query("total"), MonitoredRequestCountMetric: {GoodCountMetric: query("good")} } },
    Goal: {AttainmentGoal: c.target * 100, Interval: {RollingInterval: {Duration: c.window_days, DurationUnit: "DAY"}}},
    BurnRateConfigurations: c.burn_rate_windows_minutes.map(LookBackWindowMinutes => ({LookBackWindowMinutes})) };
}
