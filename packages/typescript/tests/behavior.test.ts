import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  analyzeBehavior,
  annotateBehavior,
  BEHAVIOR_FLAG,
  newSpan,
  otlpJson,
  Pipeline,
  profileTrace,
  reconstructTrace,
  type Span,
  type TraceBatch,
} from "../src/index.js";
import { ALL_FIXTURES, loadFixture, REPO } from "./helpers.js";

const batch = (spans: Span[]): TraceBatch => ({
  resourceSpans: [
    {
      resource: spans[0]!.resource,
      scopeSpans: [{ scope: spans[0]!.scope, spans, schemaUrl: "" }],
      schemaUrl: "",
    },
  ],
});
const tool = (i: number, start = BigInt(i * 10), end = start + 5n): Span =>
  newSpan({
    traceId: "a".repeat(32),
    spanId: i.toString(16).padStart(16, "0"),
    name: "SECRET",
    startTimeUnixNano: start,
    endTimeUnixNano: end,
    attributes: {
      "gen_ai.operation.name": "execute_tool",
      "gen_ai.tool.name": "tool",
      "gen_ai.tool.call.arguments": "SECRET",
    },
  });

describe("behavior parity with Python", () => {
  for (const fixture of ALL_FIXTURES)
    it(fixture, () => {
      const input = loadFixture(fixture),
        saved = otlpJson.stringify(input);
      const golden: unknown = JSON.parse(
        readFileSync(join(REPO, "tests/golden/behavior@1", fixture), "utf8"),
      );
      expect(analyzeBehavior(input)).toEqual(golden);
      expect(otlpJson.stringify(input)).toBe(saved);
      expect(
        analyzeBehavior(new Pipeline().processBatch(loadFixture(fixture))),
      ).toEqual(golden);
    });
});
it("reports sequential loops and explicitly annotates roots", () => {
  const input = batch([tool(1), tool(2), tool(3)]);
  const report = annotateBehavior(input);
  expect(report.traces[0]!.findings.map((f) => f.code)).toEqual([
    "BEHAVIOR-STAGNATION",
    "BEHAVIOR-TOOL-LOOP",
  ]);
  expect(
    input.resourceSpans[0]!.scopeSpans[0]!.spans.every(
      (s) => s.attributes[BEHAVIOR_FLAG],
    ),
  ).toBe(true);
  expect(JSON.stringify(report)).not.toContain("SECRET");
});
it("distinguishes concurrency from loops and accounts for overlapping intervals", () => {
  const spans = Array.from({ length: 8 }, (_, i) => tool(i + 1, 1n, 101n));
  expect(
    analyzeBehavior(batch(spans)).traces[0]!.findings.map((f) => f.code),
  ).toEqual(["BEHAVIOR-FAN-OUT"]);
  expect(profileTrace(spans)).toMatchObject({
    wall_ns: 100,
    work_ns: 800,
    active_ns: 100,
    peak_concurrency: 8,
  });
  expect(
    profileTrace([tool(1, 1n, 5n), tool(2, 5n, 10n)]).peak_concurrency,
  ).toBe(1);
});
it("does not infer repeated calls without arguments", () => {
  const spans = [tool(1), tool(2), tool(3)];
  spans.forEach((s) => delete s.attributes["gen_ai.tool.call.arguments"]);
  expect(analyzeBehavior(batch(spans)).traces[0]!.findings).toEqual([]);
});
it("reports cycles, invalid timestamps and duplicate IDs", () => {
  const a = tool(1),
    b = tool(2);
  a.parentSpanId = b.spanId;
  b.parentSpanId = a.spanId;
  expect(reconstructTrace([a, b]).cycles).toEqual([[a.spanId, b.spanId]]);
  expect(analyzeBehavior(batch([a, b])).traces[0]!.rules_evaluated).toBe(false);
  expect(reconstructTrace([a, a]).duplicate_span_ids).toEqual([a.spanId]);
  expect(analyzeBehavior(batch([tool(3, 0n)])).traces[0]!.rules_evaluated).toBe(
    false,
  );
});
it("uses the shared timeout table and only failed spans", () => {
  const s = tool(1);
  s.attributes["error.type"] = "botocore.ModelTimeoutException";
  expect(analyzeBehavior(batch([s])).traces[0]!.findings).toEqual([]);
  s.status.code = "STATUS_CODE_ERROR";
  expect(analyzeBehavior(batch([s])).traces[0]!.findings[0]!.code).toBe(
    "BEHAVIOR-TIMEOUT",
  );
  delete s.attributes["error.type"];
  s.attributes["http.response.status_code"] = 504;
  expect(analyzeBehavior(batch([s])).traces[0]!.findings[0]!.code).toBe(
    "BEHAVIOR-TIMEOUT",
  );
});
it.each([
  { repeat_threshold: 1 },
  { retry_threshold: 2.5 },
  { slow_span_ms: NaN },
])("rejects invalid thresholds %j", (opts) => {
  expect(() => analyzeBehavior({ resourceSpans: [] }, opts)).toThrow();
});
