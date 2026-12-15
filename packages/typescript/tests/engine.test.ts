import { describe, expect, it } from "vitest";
import { fingerprint, loadMapping, newScope, newSpan, Pipeline, Report, RuleEngine, TraceState, TraceStateStore } from "../src/index.js";

const strands = newScope("strands.telemetry.tracer", "1.69.0");

describe("RuleEngine", () => {
  it("reports an unverified source version once", () => {
    const engine = new RuleEngine(loadMapping());
    const report = new Report();
    for (const id of ["a", "b"]) {
      engine.apply(newSpan({ traceId: "t", spanId: id, name: "x", scope: strands }), new TraceState(), report);
    }
    expect(report.findings.map((f) => f.code)).toEqual(["MAPPING-VERSION-UNVERIFIED"]);
  });

  it("derives the provider from the request model, or reports it unknown", () => {
    const engine = new RuleEngine(loadMapping());
    const chat = (model: string) =>
      newSpan({
        traceId: "t",
        spanId: model,
        name: "chat",
        scope: strands,
        attributes: { "gen_ai.operation.name": "chat", "gen_ai.provider.name": "strands-agents", "gen_ai.request.model": model },
      });
    const report = new Report();
    const bedrock = chat("us.anthropic.claude-sonnet-4-5-v1:0");
    const other = chat("local-model");
    engine.apply(bedrock, new TraceState(), report);
    engine.apply(other, new TraceState(), report);
    expect(bedrock.attributes["gen_ai.provider.name"]).toBe("aws.bedrock");
    expect(other.attributes["gen_ai.provider.name"]).toBeUndefined();
    expect(report.findings.map((f) => f.code)).toContain("GENAI-PROVIDER-UNKNOWN");
  });

  it("keeps per-trace state for streaming and evicts the oldest trace", () => {
    const store = new TraceStateStore(2);
    const a = store.get("a");
    store.get("b");
    store.get("a");
    store.get("c");
    expect(store.size).toBe(2);
    expect(store.get("a")).toBe(a);
  });
});

describe("Pipeline", () => {
  it("streams spans and copies session.id onto the root", () => {
    const p = new Pipeline();
    const agent = newSpan({
      traceId: "t",
      spanId: "agent",
      parentSpanId: "root",
      name: "invoke_agent a",
      scope: strands,
      attributes: { "gen_ai.operation.name": "invoke_agent", "session.id": "s-1" },
    });
    const root = newSpan({ traceId: "t", spanId: "root", name: "invoke_graph", scope: strands });
    p.processSpan(agent);
    p.processSpan(root);
    expect(root.attributes["session.id"]).toBe("s-1");
    expect(p.states.size).toBe(0);
  });

  it("fingerprints tool arguments before redaction removes them", () => {
    const tool = newSpan({
      traceId: "t",
      spanId: "tool",
      name: "execute_tool x",
      attributes: { "gen_ai.operation.name": "execute_tool", "gen_ai.tool.call.arguments": '{"id": 1}' },
    });
    const digest = fingerprint(tool);
    new Pipeline().processSpan(tool);
    expect(tool.attributes["gen_ai.tool.call.arguments"]).toBeUndefined();
    expect(tool.attributes["agentic_observability_aws.tool.call.fingerprint"]).toBe(digest);
    expect(digest).toMatch(/^[0-9a-f]{16}$/);
  });

  it("still redacts when normalization throws", () => {
    const p = new Pipeline();
    (p.engine as unknown as { apply: () => void }).apply = () => {
      throw new Error("broken rule");
    };
    const s = newSpan({ traceId: "t", spanId: "s", name: "chat", attributes: { "gen_ai.input.messages": "x" } });
    p.processSpan(s);
    expect(p.normalizeFailures).toBe(1);
    expect(s.attributes["gen_ai.input.messages"]).toBeUndefined();
  });

  it("can skip redaction", () => {
    const s = newSpan({ traceId: "t", spanId: "s", name: "chat", attributes: { "gen_ai.input.messages": "x" } });
    new Pipeline({ redaction: null }).processSpan(s);
    expect(s.attributes["gen_ai.input.messages"]).toBe("x");
  });
});


it.each([0, -1, 1.5, Infinity, NaN, Number.MAX_SAFE_INTEGER + 1])("rejects unsafe trace capacity %s", (maxTraces) => {
  expect(() => new Pipeline({maxTraces})).toThrow(RangeError);
});
