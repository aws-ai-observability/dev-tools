/**
 * `ReconcilingSpanExporter`, `reconcilingSpanProcessor()` and `configure()` for OpenTelemetry JS
 * (backlog T-05, ADR-0002).
 *
 * The SDK calls span processors in registration order and spans are read-only after they end, so
 * the toolkit wraps exporters instead: every span is reconciled, enriched and redacted on the
 * export path, after it ended and before any byte leaves the process. Cross-span rules keep
 * per-trace state between batches.
 */

import { type Attributes as OtelAttributes, type AttributeValue, type HrTime, ProxyTracerProvider, trace } from "@opentelemetry/api";
import {
  BatchSpanProcessor,
  type ReadableSpan,
  SimpleSpanProcessor,
  type SpanExporter,
  type SpanProcessor,
} from "@opentelemetry/sdk-trace-base";
import { type Attributes, type AttrValue, type Span, endOrder, newResource, newSpan, SPAN_KINDS, STATUS_CODES } from "./model.js";
import { Pipeline, type PipelineConfig } from "./pipeline.js";

type ExportResult = Parameters<Parameters<SpanExporter["export"]>[1]>[0];
const FAILED = 1 as ExportResult["code"];

function toNanos(t: HrTime): bigint {
  return BigInt(t[0]) * 1_000_000_000n + BigInt(t[1]);
}

function toHrTime(ns: bigint): HrTime {
  return [Number(ns / 1_000_000_000n), Number(ns % 1_000_000_000n)];
}

function copyAttributes(attrs: OtelAttributes | undefined): Attributes {
  const out: Attributes = Object.create(null) as Attributes;
  for (const [k, v] of Object.entries(attrs ?? {})) {
    if (v === undefined) continue;
    out[k] = Array.isArray(v) ? [...(v as AttrValue[])] : (v as AttrValue);
  }
  return out;
}

function isOtelScalar(v: unknown): v is string | number | boolean {
  return typeof v === "string" || typeof v === "number" || typeof v === "boolean";
}

/** Back to OpenTelemetry JS attribute values: primitives and homogeneous primitive arrays. */
function toOtelAttributes(attrs: Attributes): OtelAttributes {
  const out: OtelAttributes = Object.create(null) as OtelAttributes;
  for (const [k, v] of Object.entries(attrs)) {
    if (isOtelScalar(v)) out[k] = v;
    else if (typeof v === "bigint") out[k] = Number(v);
    else if (Array.isArray(v) && v.every((x) => x === null || isOtelScalar(x))) {
      out[k] = v as AttributeValue;
    } else if (v !== null && v !== undefined) {
      out[k] = JSON.stringify(v, (_key, x: unknown) => (typeof x === "bigint" ? x.toString() : x));
    }
  }
  return out;
}

function fromReadable(s: ReadableSpan): Span {
  const ctx = s.spanContext();
  const scope = s.instrumentationScope;
  return newSpan({
    traceId: ctx.traceId,
    spanId: ctx.spanId,
    parentSpanId: s.parentSpanContext?.spanId ?? "",
    name: s.name,
    kind: SPAN_KINDS[s.kind + 1] ?? "SPAN_KIND_INTERNAL",
    startTimeUnixNano: toNanos(s.startTime),
    endTimeUnixNano: toNanos(s.endTime),
    attributes: copyAttributes(s.attributes),
    events: s.events.map((e) => ({
      name: e.name,
      timeUnixNano: toNanos(e.time),
      attributes: copyAttributes(e.attributes),
      droppedAttributesCount: e.droppedAttributesCount ?? 0,
    })),
    links: s.links.map((l) => ({
      traceId: l.context.traceId,
      spanId: l.context.spanId,
      traceState: l.context.traceState?.serialize() ?? "",
      attributes: copyAttributes(l.attributes),
      droppedAttributesCount: l.droppedAttributesCount ?? 0,
    })),
    status: { code: STATUS_CODES[s.status.code] ?? "STATUS_CODE_UNSET", message: s.status.message ?? "" },
    droppedAttributesCount: s.droppedAttributesCount,
    droppedEventsCount: s.droppedEventsCount,
    droppedLinksCount: s.droppedLinksCount,
    resource: newResource(copyAttributes(s.resource.attributes as OtelAttributes)),
    scope: {
      name: scope.name,
      version: scope.version ?? "",
      attributes: {},
      droppedAttributesCount: 0,
      schemaUrl: scope.schemaUrl ?? "",
    },
  });
}

function toReadable(m: Span, original: ReadableSpan): ReadableSpan {
  return {
    name: original.name,
    kind: original.kind,
    spanContext: () => original.spanContext(),
    ...(original.parentSpanContext ? { parentSpanContext: original.parentSpanContext } : {}),
    startTime: original.startTime,
    endTime: original.endTime,
    duration: original.duration,
    ended: original.ended,
    resource: original.resource,
    instrumentationScope: original.instrumentationScope,
    attributes: toOtelAttributes(m.attributes),
    events: m.events.map((e) => ({
      name: e.name,
      time: toHrTime(e.timeUnixNano),
      attributes: toOtelAttributes(e.attributes),
      droppedAttributesCount: e.droppedAttributesCount,
    })),
    links: original.links.map((l, i) => ({
      ...l,
      attributes: toOtelAttributes(m.links[i]?.attributes ?? {}),
    })),
    status: {
      code: original.status.code,
      ...(m.status.message ? { message: m.status.message } : {}),
    },
    droppedAttributesCount: original.droppedAttributesCount,
    droppedEventsCount: original.droppedEventsCount,
    droppedLinksCount: original.droppedLinksCount,
  };
}

export class ReconcilingSpanExporter implements SpanExporter {
  readonly pipeline: Pipeline;
  batchFailures = 0;

  constructor(
    readonly exporter: SpanExporter,
    config: PipelineConfig = {},
  ) {
    this.pipeline = new Pipeline(config);
  }

  transform(spans: ReadableSpan[]): ReadableSpan[] {
    const models = spans.map(fromReadable);
    for (const m of endOrder(models)) this.pipeline.processSpan(m);
    return models.map((m, i) => toReadable(m, spans[i]!));
  }

  export(spans: ReadableSpan[], resultCallback: (result: ExportResult) => void): void {
    let out: ReadableSpan[];
    try {
      out = this.transform(spans);
    } catch {
      // Fail closed: an unprocessed batch may contain unredacted content (ADR-0004).
      this.batchFailures += 1;
      resultCallback({ code: FAILED, error: new Error("agentic-observability-aws: batch processing failed") });
      return;
    }
    this.exporter.export(out, resultCallback);
  }

  shutdown(): Promise<void> {
    return this.exporter.shutdown();
  }

  forceFlush(): Promise<void> {
    return this.exporter.forceFlush?.() ?? Promise.resolve();
  }
}

/**
 * A `BatchSpanProcessor` (or `SimpleSpanProcessor` with `{ batch: false }`) whose exporter is
 * wrapped, for new providers: `new NodeTracerProvider({ spanProcessors: [reconcilingSpanProcessor(exporter)] })`.
 */
export function reconcilingSpanProcessor(
  exporter: SpanExporter,
  config: PipelineConfig = {},
  options: { batch?: boolean } = {},
): SpanProcessor {
  const wrapped = new ReconcilingSpanExporter(exporter, config);
  return options.batch === false ? new SimpleSpanProcessor(wrapped) : new BatchSpanProcessor(wrapped);
}

export interface ConfigureResult {
  provider: string;
  wrapped: string[];
  alreadyWrapped: string[];
  /** Processors without a reachable exporter; wrap their exporters in `ReconcilingSpanExporter`. */
  notWrapped: string[];
}

export class ConfigurationError extends Error {
  override name = "ConfigurationError";
}

function nameOf(o: unknown): string {
  return (o as { constructor?: { name?: string } })?.constructor?.name ?? typeof o;
}

interface WithExporter {
  _exporter?: SpanExporter;
}

/**
 * Reconcile, enrich and redact every span the installed provider exports (ADR-0002).
 *
 * Call it once, after the provider and its processors are set up (`NodeSDK.start()`, ADOT). It
 * wraps the exporters of the provider's `BatchSpanProcessor` and `SimpleSpanProcessor` instances
 * and never installs a second provider.
 */
export function configure(
  config: PipelineConfig & { tracerProvider?: unknown } = {},
): ConfigureResult {
  const { tracerProvider, ...pipelineConfig } = config;
  let provider: unknown = tracerProvider ?? trace.getTracerProvider();
  if (provider instanceof ProxyTracerProvider) provider = provider.getDelegate();
  const multi = (provider as { _activeSpanProcessor?: { _spanProcessors?: unknown[] } })
    ._activeSpanProcessor;
  const processors = multi?._spanProcessors;
  if (!Array.isArray(processors)) {
    throw new ConfigurationError(
      `no OpenTelemetry SDK tracer provider is installed (${nameOf(provider)}); start the SDK ` +
        "first, or build the provider with reconcilingSpanProcessor(exporter)",
    );
  }
  const result: ConfigureResult = {
    provider: nameOf(provider),
    wrapped: [],
    alreadyWrapped: [],
    notWrapped: [],
  };
  for (const p of processors) {
    const holder = p as WithExporter;
    const isKnown = p instanceof BatchSpanProcessor || p instanceof SimpleSpanProcessor;
    if (!isKnown || !holder._exporter) {
      result.notWrapped.push(nameOf(p));
      continue;
    }
    if (holder._exporter instanceof ReconcilingSpanExporter) {
      result.alreadyWrapped.push(nameOf(holder._exporter.exporter));
      continue;
    }
    result.wrapped.push(nameOf(holder._exporter));
    holder._exporter = new ReconcilingSpanExporter(holder._exporter, pipelineConfig);
  }
  return result;
}
