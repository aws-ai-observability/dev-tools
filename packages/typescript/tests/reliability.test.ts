import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { expect, it, vi } from "vitest";
import type { Meter } from "@opentelemetry/api";
import { applicationSignalsSlo, evaluateGate, emitSliCounters, otlpJson, parseReliabilityConfig, sliCounters } from "../src/index.js";
import { REPO } from "./helpers.js";

const cases = join(REPO, "tests/reliability/cases");
function load(name = "pass") {
  const data = JSON.parse(readFileSync(join(cases, `${name}.json`), "utf8"));
  return { batch: otlpJson.parse(JSON.stringify(data.otlp)), config: parseReliabilityConfig(data.config) };
}
for (const file of readdirSync(cases).filter(f => f.endsWith(".json"))) {
  it(`matches Python reliability golden: ${file}`, () => {
    const {batch, config} = load(file.slice(0,-5));
    const before = otlpJson.stringify(batch);
    const report = {gate: evaluateGate(batch,config), slo: applicationSignalsSlo(config)};
    expect(report).toEqual(JSON.parse(readFileSync(join(REPO,"tests/golden/reliability@1",file),"utf8")));
    expect(otlpJson.stringify(batch)).toBe(before);
    for (const rs of batch.resourceSpans) for (const ss of rs.scopeSpans) ss.spans.reverse();
    expect(evaluateGate(batch,config)).toEqual(report.gate);
    expect(JSON.stringify(report)).not.toContain("SYNTHETIC PRIVATE CONTENT");
  });
}
it("counts missing outcomes as bad, and rejects duplicates before emitting", () => {
  const {batch,config} = load("unknown");
  expect(sliCounters(batch,config)).toMatchObject({good:2,total:3,unknown:1});
  const add = vi.fn(), createCounter = vi.fn(() => ({add}));
  emitSliCounters(batch,config,{createCounter} as unknown as Meter);
  expect(createCounter).toHaveBeenCalledTimes(3);
  expect(add).toHaveBeenCalledWith(3, {"service.name":"synthetic-checkout", "gen_ai.agent.name":"checkout", "deployment.environment.name":"test"});
  batch.resourceSpans.push(batch.resourceSpans[0]!);
  createCounter.mockClear();
  expect(() => emitSliCounters(batch,config,{createCounter} as unknown as Meter)).toThrow("duplicate");
  expect(createCounter).not.toHaveBeenCalled();
});
it.each([{target:0},{target:1.1},{target:NaN},{target:"0.99"},{threshold_ms:5},{min_samples:0},
  {min_samples:true},{extra:"secret"},{burn_rate_windows_minutes:[1,1]},
  {burn_rate_windows_minutes:[10081]},{burn_rate_windows_minutes:[false]}, {window_days:31},
  {namespace:":invalid"},{sli:"agent.execution.duration"},{period_seconds:61},{name:"bad/name"}])("rejects invalid config %j", changes => {
  const {config} = load();
  expect(() => parseReliabilityConfig({...config,...changes})).toThrow();
});
