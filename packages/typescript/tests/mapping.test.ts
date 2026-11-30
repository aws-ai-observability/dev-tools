import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { parse } from "yaml";
import { loadMapping, MappingError, parseMapping } from "../src/index.js";
import { REPO } from "./helpers.js";

const FILE = join(REPO, "specifications", "attribute-mappings", "otel-genai@0.1.0.yaml");
const data = (): Record<string, unknown> => parse(readFileSync(FILE, "utf8")) as Record<string, unknown>;

describe("mapping files", () => {
  it("loads the shared otel-genai@0.1.0 mapping", () => {
    const m = loadMapping();
    expect(m.target).toBe("otel-genai@0.1.0");
    expect(m.rules.map((r) => r.action)).toContain("usage_rollup");
    expect(Object.keys(m.sources)).toEqual(["strands-agents", "opentelemetry-instrumentation-botocore"]);
  });

  it("validates against the shared JSON Schema", () => {
    const bad = data();
    (bad.rules as Record<string, unknown>[])[0]!.action = "explode";
    expect(() => parseMapping(bad)).toThrow(MappingError);
    const extra = data();
    extra.unexpected = true;
    expect(() => parseMapping(extra)).toThrow(/invalid mapping file/);
  });

  it("checks what the schema cannot express", () => {
    const dupe = data();
    const rules = dupe.rules as Record<string, unknown>[];
    rules.push({ ...rules[0]! });
    expect(() => parseMapping(dupe)).toThrow(/duplicate rule ids/);
    const undeclared = data();
    (undeclared.rules as Record<string, unknown>[])[0]!.applies_to = ["nobody@1.0"];
    expect(() => parseMapping(undeclared)).toThrow(/undeclared sources/);
    const regex = data();
    const fixup = (regex.rules as Record<string, unknown>[]).find((r) => r.action === "provider_fixup")!;
    fixup.derive = [{ from: "request_model", matches: "(", provider: "x" }];
    expect(() => parseMapping(regex)).toThrow(/invalid regular expression/);
  });

  it("reports a missing file", () => {
    expect(() => loadMapping("does-not-exist@0")).toThrow(/not found/);
  });
});
