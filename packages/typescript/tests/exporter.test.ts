import { context, ProxyTracerProvider, SpanStatusCode, trace } from "@opentelemetry/api";
import {
  BasicTracerProvider,
  BatchSpanProcessor,
  InMemorySpanExporter,
  type ReadableSpan,
  SimpleSpanProcessor,
  type SpanExporter,
} from "@opentelemetry/sdk-trace-base";
import { afterEach, describe, expect, it } from "vitest";
import { configure, ConfigurationError, ReconcilingSpanExporter, reconcilingSpanProcessor } from "../src/index.js";

function emit(provider: BasicTracerProvider): void {
  const tracer = provider.getTracer("strands.telemetry.tracer", "1.68.0");
  tracer.startActiveSpan("invoke_agent support", (agent) => {
    agent.setAttribute("gen_ai.operation.name", "invoke_agent");
    agent.setAttribute("gen_ai.system", "strands-agents");
    agent.setAttribute("session.id", "s-1");
    const chat = tracer.startSpan("chat", {}, trace.setSpan(context.active(), agent));
    chat.setAttribute("gen_ai.operation.name", "chat");
    chat.setAttribute("gen_ai.system", "strands-agents");
    chat.setAttribute("gen_ai.request.model", "us.amazon.nova-lite-v1:0");
    chat.setAttribute("gen_ai.usage.prompt_tokens", 42);
    chat.setAttribute("gen_ai.input.messages", "secret prompt");
    chat.addEvent("gen_ai.user.message", { content: "secret prompt" });
    chat.setStatus({ code: SpanStatusCode.ERROR, message: "mail jane@example.com" });
    chat.end();
    agent.end();
  });
}

const byName = (spans: ReadableSpan[], name: string) => spans.find((s) => s.name === name)!;

afterEach(() => {
  trace.disable();
});

describe("ReconcilingSpanExporter", () => {
  it("reconciles and redacts on the export path", async () => {
    const memory = new InMemorySpanExporter();
    const provider = new BasicTracerProvider({ spanProcessors: [reconcilingSpanProcessor(memory, {}, { batch: false })] });
    emit(provider);
    await provider.forceFlush();
    const spans = memory.getFinishedSpans();
    const chat = byName(spans, "chat");
    expect(chat.attributes).toEqual({
      "gen_ai.operation.name": "chat",
      "gen_ai.provider.name": "aws.bedrock",
      "gen_ai.request.model": "us.amazon.nova-lite-v1:0",
      "gen_ai.usage.input_tokens": 42,
    });
    expect(chat.events).toEqual([]);
    expect(chat.status).toEqual({ code: SpanStatusCode.ERROR, message: "mail [REDACTED:email]" });
    expect(chat.spanContext().spanId).toHaveLength(16);
    expect(chat.parentSpanContext?.spanId).toBe(byName(spans, "invoke_agent support").spanContext().spanId);
    const agent = byName(spans, "invoke_agent support");
    expect(agent.attributes["gen_ai.system"]).toBeUndefined();
    expect(agent.attributes["gen_ai.provider.name"]).toBeUndefined();
  });

  it("fails the batch closed when processing throws", () => {
    const memory = new InMemorySpanExporter();
    const exporter = new ReconcilingSpanExporter(memory);
    exporter.transform = () => {
      throw new Error("private prompt payload");
    };
    let code: number | undefined;
    exporter.export([{} as ReadableSpan], (r) => {
      code = r.code;
      expect(r.error?.message).not.toContain("private prompt payload");
    });
    expect(code).toBe(1);
    expect(exporter.batchFailures).toBe(1);
    expect(memory.getFinishedSpans()).toEqual([]);
  });
});

describe("configure", () => {
  it("wraps the exporters of the installed provider, once", async () => {
    const memory = new InMemorySpanExporter();
    const batch = new InMemorySpanExporter();
    const custom = { onStart() {}, onEnd() {}, async shutdown() {}, async forceFlush() {} };
    const provider = new BasicTracerProvider({
      spanProcessors: [new SimpleSpanProcessor(memory), new BatchSpanProcessor(batch), custom],
    });
    trace.setGlobalTracerProvider(provider);
    expect(trace.getTracerProvider()).toBeInstanceOf(ProxyTracerProvider);
    const result = configure();
    expect(result).toEqual({
      provider: "BasicTracerProvider",
      wrapped: ["InMemorySpanExporter", "InMemorySpanExporter"],
      alreadyWrapped: [],
      notWrapped: ["Object"],
    });
    expect(configure().alreadyWrapped).toHaveLength(2);
    emit(provider);
    await provider.forceFlush();
    for (const exporter of [memory, batch]) {
      expect(byName(exporter.getFinishedSpans(), "chat").attributes["gen_ai.input.messages"]).toBeUndefined();
    }
  });

  it("needs an SDK provider", () => {
    expect(() => configure()).toThrow(ConfigurationError);
  });

  it("forwards shutdown and flush", async () => {
    const calls: string[] = [];
    const inner: SpanExporter = {
      export: (_s, cb) => cb({ code: 0 }),
      shutdown: async () => {
        calls.push("shutdown");
      },
      forceFlush: async () => {
        calls.push("flush");
      },
    };
    const exporter = new ReconcilingSpanExporter(inner);
    await exporter.forceFlush();
    await exporter.shutdown();
    expect(calls).toEqual(["flush", "shutdown"]);
  });
});
