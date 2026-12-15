import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { endOrder, otlpJson, OtlpJsonError, spanCount, spansOf, traces } from "../src/index.js";
import { ALL_FIXTURES, FIXTURES, loadFixture } from "./helpers.js";

describe("OTLP/JSON codec", () => {
  for (const fixture of ALL_FIXTURES) {
    it(`round-trips ${fixture}`, () => {
      const batch = loadFixture(fixture);
      const again = otlpJson.parse(otlpJson.stringify(batch));
      expect(otlpJson.toObject(again)).toEqual(otlpJson.toObject(batch));
      expect(spanCount(batch)).toBeGreaterThan(0);
    });
  }

  it("decodes every AnyValue kind", () => {
    const v = otlpJson.decodeValue;
    expect(v({ stringValue: "a" })).toBe("a");
    expect(v({ boolValue: true })).toBe(true);
    expect(v({ intValue: "42" })).toBe(42);
    expect(v({ intValue: "9223372036854775807" })).toBe(9223372036854775807n);
    expect(v({ doubleValue: 0.5 })).toBe(0.5);
    expect(v({ doubleValue: "Infinity" })).toBe(Infinity);
    expect(v({ arrayValue: { values: [{ intValue: 1 }, { stringValue: "x" }] } })).toEqual([1, "x"]);
    expect(v({ kvlistValue: { values: [{ key: "k", value: { boolValue: false } }] } })).toEqual({
      k: false,
    });
    expect(v({ bytesValue: "AQI=" })).toEqual(new Uint8Array([1, 2]));
    expect(v({})).toBeNull();
    expect(otlpJson.encodeValue(9223372036854775807n)).toEqual({ intValue: "9223372036854775807" });
    expect(otlpJson.encodeValue(1.5)).toEqual({ doubleValue: 1.5 });
  });

  it("accepts integer enums, base64 IDs and JSON Lines", () => {
    const line = JSON.stringify({
      resourceSpans: [
        {
          scopeSpans: [
            {
              scope: { name: "s" },
              spans: [
                { traceId: "AAECAwQFBgcICQoLDA0ODw==", spanId: "AAECAwQFBgc=", name: "x", kind: 3, status: { code: 2 } },
              ],
            },
          ],
        },
      ],
    });
    const batch = otlpJson.parse(`${line}\n${line}\n`);
    const spans = [...spansOf(batch)];
    expect(spans).toHaveLength(2);
    expect(spans[0]!.traceId).toBe("000102030405060708090a0b0c0d0e0f");
    expect(spans[0]!.spanId).toBe("0001020304050607");
    expect(spans[0]!.kind).toBe("SPAN_KIND_CLIENT");
    expect(spans[0]!.status.code).toBe("STATUS_CODE_ERROR");
  });

  it("rejects what is not a trace request", () => {
    expect(() => otlpJson.parse("{}")).toThrow(OtlpJsonError);
    expect(() => otlpJson.parse("not json")).toThrow(OtlpJsonError);
  });

  it("orders spans children first, by end time", () => {
    const batch = loadFixture("strands/1.68.0/default/multi_agent_graph.json");
    for (const spans of traces(batch).values()) {
      const ordered = endOrder(spans);
      const seen = new Set<string>();
      for (const s of ordered) {
        for (const child of spans.filter((c) => c.parentSpanId === s.spanId)) {
          expect(seen.has(child.spanId)).toBe(true);
        }
        seen.add(s.spanId);
      }
    }
    expect(readFileSync(join(FIXTURES, "README.md"), "utf8")).toContain("fixture");
  });
});


it("treats prototype-shaped attribute keys as data", () => {
  const attrs = otlpJson.decodeAttributes([
    {key: "__proto__", value: {kvlistValue: {values: [{key: "injected", value: {boolValue: true}}]}}},
    {key: "constructor", value: {stringValue: "telemetry"}},
  ]);
  expect(Object.getPrototypeOf(attrs)).toBeNull();
  expect(Object.hasOwn(attrs, "__proto__")).toBe(true);
  expect(attrs.injected).toBeUndefined();
  expect(otlpJson.decodeAttributes(otlpJson.encodeAttributes(attrs))).toEqual(attrs);
});
