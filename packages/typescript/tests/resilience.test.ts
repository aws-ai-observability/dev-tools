import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";
import {
  annotateExperiment, compareExperiment, EXPERIMENT_PREFIX, otlpJson, parseExperiment,
  Pipeline, spansOf, type Experiment,
} from "../src/index.js";
import { REPO } from "./helpers.js";

const cases = join(REPO, "tests/chaos/cases");
function load(name = "recovered") {
  const data = JSON.parse(readFileSync(join(cases, `${name}.json`), "utf8"));
  return { batch: otlpJson.parse(JSON.stringify(data.otlp)), experiment: parseExperiment(data.experiment) };
}
for (const file of readdirSync(cases).filter((f) => f.endsWith(".json"))) {
  it(`matches Python chaos golden: ${file}`, () => {
    const { batch, experiment } = load(file.slice(0, -5));
    const saved = otlpJson.stringify(batch);
    const golden: unknown = JSON.parse(readFileSync(join(REPO, "tests/golden/resilience@1", file), "utf8"));
    expect(compareExperiment(batch, experiment)).toEqual(golden);
    expect(otlpJson.stringify(batch)).toBe(saved);
    batch.resourceSpans.reverse();
    expect(compareExperiment(batch, experiment)).toEqual(golden);
    expect(compareExperiment(new Pipeline().processBatch(batch), experiment)).toEqual(golden);
    expect(JSON.stringify(golden)).not.toContain("SYNTHETIC PRIVATE CONTENT");
    expect(JSON.stringify(golden)).not.toContain("synthetic request");
  });
}
it("counts requests once, compares degradation and requires trailing recovery", () => {
  const { batch, experiment } = load();
  const r = compareExperiment(batch, experiment);
  expect(r.phases.baseline.requests).toBe(3);
  expect(r.comparison).toEqual({ status: "compared", latency_p95_change_pct: 400,
    failure_rate_change_pp: 100, degraded: true });
  expect(r.recovery).toEqual({ status: "recovered", time_to_recovery_ms: 100, stable_samples: 3 });
  const roots = [...spansOf(batch)].filter((s) => !s.parentSpanId);
  roots.at(-1)!.status.code = "STATUS_CODE_UNSET";
  expect(compareExperiment(batch, experiment).recovery.status).toBe("not_observed");
  roots.at(-1)!.status.code = "STATUS_CODE_OK";
  roots.at(-3)!.status.code = "STATUS_CODE_ERROR";
  roots.at(-3)!.endTimeUnixNano = roots.at(-1)!.endTimeUnixNano;
  expect(compareExperiment(batch, experiment, { recovery_consecutive: 1 }).recovery.status).toBe("not_observed");
});
it("annotates explicitly and idempotently and preserves conflicting metadata", () => {
  const { batch, experiment } = load();
  const original = compareExperiment(batch, experiment);
  expect(annotateExperiment(batch, experiment)).toEqual({ annotated_traces: 9, excluded_traces: {} });
  const saved = otlpJson.stringify(batch);
  annotateExperiment(batch, experiment);
  expect(otlpJson.stringify(batch)).toBe(saved);
  expect(compareExperiment(batch, experiment)).toEqual(original);
  const root = [...spansOf(batch)][0]!;
  root.attributes[EXPERIMENT_PREFIX + "id"] = "other";
  expect(annotateExperiment(batch, experiment).excluded_traces).toEqual({ annotation_conflict: 1 });
  expect(root.attributes[EXPERIMENT_PREFIX + "id"]).toBe("other");
});
it.each(["service", "missing", "duplicate", "cycle", "zero", "outside", "crosses", "multi-root", "child-time"])(
  "excludes %s traces", (mutation) => {
    const { batch, experiment } = load();
    const [root, child] = [...spansOf(batch)];
    const reasons: Record<string, string> = { service: "service_mismatch", outside: "outside_windows",
      crosses: "outside_windows", "multi-root": "root_count" };
    if (mutation === "service") root!.resource.attributes["service.name"] = "other";
    if (mutation === "missing") child!.parentSpanId = "f".repeat(16);
    if (mutation === "duplicate") child!.spanId = root!.spanId;
    if (mutation === "cycle") child!.parentSpanId = child!.spanId;
    if (mutation === "zero") root!.startTimeUnixNano = 0n;
    if (mutation === "outside") {
      root!.startTimeUnixNano = root!.endTimeUnixNano = BigInt(experiment.recovery.end_unix_nano);
      child!.startTimeUnixNano = child!.endTimeUnixNano = root!.endTimeUnixNano;
    }
    if (mutation === "crosses") root!.endTimeUnixNano = BigInt(experiment.baseline.end_unix_nano) + 1n;
    if (mutation === "multi-root") child!.parentSpanId = "";
    if (mutation === "child-time") child!.endTimeUnixNano = root!.endTimeUnixNano + 1n;
    expect(compareExperiment(batch, experiment).excluded_traces).toEqual({ [reasons[mutation] ?? "invalid_trace"]: 1 });
  },
);
it.each([
  { min_samples: true }, { min_samples: 0 }, { recovery_consecutive: 2.5 },
  { latency_tolerance_pct: NaN }, { failure_tolerance_pp: Infinity },
  { latency_tolerance_pct: -1 }, { unexpected: 1 },
])("rejects invalid options %j", (options) => {
  const { batch, experiment } = load();
  expect(() => compareExperiment(batch, experiment, options as never)).toThrow();
});
it.each([
  ["id", "secret\ntext"], ["id", ""], ["tool", "shell"], ["fault", "arbitrary payload"],
  ["schema_version", 1], ["unexpected", "data"],
])("rejects invalid metadata %s", (key, value) => {
  const { experiment } = load();
  expect(() => parseExperiment({ ...experiment, [key as string]: value })).toThrow();
});
it.each(["0", "-1", "1.2", "18446744073709551616", 123, true])("rejects invalid nanoseconds %s", (value) => {
  const { experiment } = load();
  expect(() => parseExperiment({ ...experiment, recovery: { ...experiment.recovery, end_unix_nano: value } })).toThrow();
});
it("rejects overlaps, invalid API metadata and observes exact window boundaries", () => {
  const { batch, experiment } = load();
  const invalid = { ...experiment, baseline: experiment.experiment };
  expect(() => compareExperiment(batch, invalid)).toThrow();
  expect(() => annotateExperiment(batch, {} as Experiment)).toThrow();
  const [root, child] = [...spansOf(batch)];
  root!.endTimeUnixNano = BigInt(experiment.baseline.end_unix_nano);
  expect(compareExperiment(batch, experiment).excluded_traces).toEqual({});
  root!.startTimeUnixNano = root!.endTimeUnixNano;
  child!.startTimeUnixNano = child!.endTimeUnixNano = root!.endTimeUnixNano;
  const r = compareExperiment(batch, experiment);
  expect(r.phases.baseline.requests).toBe(2);
  expect(r.phases.experiment.requests).toBe(4);
});
it.each(["id", "service_name"])("rejects trailing newlines in %s", (key) => {
  const { experiment } = load();
  expect(() => parseExperiment({ ...experiment, [key]: experiment[key as "id"] + "\n" })).toThrow();
});
it.each(["traceId", "spanId"])("excludes malformed %s", (key) => {
  const { batch, experiment } = load();
  for (const s of [...spansOf(batch)].slice(0, 2)) {
    if (key === "traceId") s.traceId = "bad";
    else if (!s.parentSpanId) s.spanId = "0".repeat(16);
  }
  expect(compareExperiment(batch, experiment).excluded_traces).toEqual({ invalid_trace: 1 });
});
it("tolerates exact thresholds and counts an OK root with recovered child errors as successful", () => {
  const { batch, experiment } = load("no-effect");
  const roots = [...spansOf(batch)].filter((s) => !s.parentSpanId);
  for (const s of roots.slice(3, 6)) s.endTimeUnixNano = s.startTimeUnixNano + 120_000_000n;
  for (const s of spansOf(batch)) if (s.parentSpanId) s.status.code = "STATUS_CODE_ERROR";
  expect(compareExperiment(batch, experiment).comparison.degraded).toBe(false);
  expect(compareExperiment(batch, experiment).phases.baseline.failure_rate).toBe(0);
  expect(compareExperiment(batch, experiment, { latency_tolerance_pct: 19 }).comparison.degraded).toBe(true);
  roots[3]!.status.code = "STATUS_CODE_ERROR";
  expect(compareExperiment(batch, experiment, { failure_tolerance_pp: 34 }).comparison.degraded).toBe(false);
});
