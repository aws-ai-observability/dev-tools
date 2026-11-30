// T-06: the TypeScript pipeline produces the same spans and change report as the Python one.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { otlpJson, Pipeline, Report } from "../src/index.js";
import { ALL_FIXTURES, GOLDEN, loadFixture } from "./helpers.js";

interface PyChange {
  rule: string;
  action: string;
  trace_id: string;
  span_id: string;
  span_name: string;
  detail?: Record<string, unknown>;
}

describe("parity with the Python SDK", () => {
  it("covers every fixture", () => {
    expect(ALL_FIXTURES.length).toBeGreaterThanOrEqual(14);
  });

  for (const fixture of ALL_FIXTURES) {
    it(fixture, () => {
      const golden = JSON.parse(readFileSync(join(GOLDEN, fixture), "utf8")) as {
        changes: PyChange[];
        output: unknown;
      };
      const report = new Report();
      const out = new Pipeline().processBatch(loadFixture(fixture), report);
      const expected = otlpJson.fromObject(golden.output);
      // Both sides go through the same encoder, so int/double spelling cannot differ.
      expect(otlpJson.toObject(out)).toEqual(otlpJson.toObject(expected));
      expect(
        report.changes.map((c) => ({
          rule: c.rule,
          action: c.action,
          trace_id: c.traceId,
          span_id: c.spanId,
          span_name: c.spanName,
          ...(c.detail ? { detail: c.detail } : {}),
        })),
      ).toEqual(golden.changes);
    });
  }
});
