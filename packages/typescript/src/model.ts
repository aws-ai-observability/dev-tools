/**
 * Internal span model (backlog T-01): the TypeScript counterpart of the Python `core.model`.
 *
 * IDs are lowercase hex strings, as in the OTLP JSON encoding. Attribute values are plain values:
 * string, boolean, number, bigint (64-bit integers beyond Number.MAX_SAFE_INTEGER), Uint8Array
 * (OTLP bytesValue), arrays (arrayValue) or objects (kvlistValue).
 */

export type AttrValue =
  | string
  | boolean
  | number
  | bigint
  | Uint8Array
  | null
  | AttrValue[]
  | { [key: string]: AttrValue };

export type Attributes = Record<string, AttrValue>;

export const SPAN_KINDS = [
  "SPAN_KIND_UNSPECIFIED",
  "SPAN_KIND_INTERNAL",
  "SPAN_KIND_SERVER",
  "SPAN_KIND_CLIENT",
  "SPAN_KIND_PRODUCER",
  "SPAN_KIND_CONSUMER",
] as const;
export const STATUS_CODES = ["STATUS_CODE_UNSET", "STATUS_CODE_OK", "STATUS_CODE_ERROR"] as const;

export interface Resource {
  attributes: Attributes;
  droppedAttributesCount: number;
  schemaUrl: string;
}

export interface Scope {
  name: string;
  version: string;
  attributes: Attributes;
  droppedAttributesCount: number;
  schemaUrl: string;
}

export interface SpanEvent {
  name: string;
  timeUnixNano: bigint;
  attributes: Attributes;
  droppedAttributesCount: number;
}

export interface Link {
  traceId: string;
  spanId: string;
  traceState: string;
  attributes: Attributes;
  droppedAttributesCount: number;
  flags?: number;
}

export interface Status {
  code: string;
  message: string;
}

export interface Span {
  traceId: string;
  spanId: string;
  parentSpanId: string;
  name: string;
  kind: string;
  startTimeUnixNano: bigint;
  endTimeUnixNano: bigint;
  attributes: Attributes;
  events: SpanEvent[];
  links: Link[];
  status: Status;
  traceState: string;
  flags?: number;
  droppedAttributesCount: number;
  droppedEventsCount: number;
  droppedLinksCount: number;
  resource: Resource;
  scope: Scope;
}

export interface ScopeSpans {
  scope: Scope;
  spans: Span[];
  schemaUrl: string;
}

export interface ResourceSpans {
  resource: Resource;
  scopeSpans: ScopeSpans[];
  schemaUrl: string;
}

/** One `ExportTraceServiceRequest`: resource → scope → spans, in input order. */
export interface TraceBatch {
  resourceSpans: ResourceSpans[];
}

export function newResource(attributes: Attributes = {}): Resource {
  return { attributes, droppedAttributesCount: 0, schemaUrl: "" };
}

export function newScope(name = "", version = ""): Scope {
  return { name, version, attributes: {}, droppedAttributesCount: 0, schemaUrl: "" };
}

export function newSpan(fields: Partial<Span> & Pick<Span, "traceId" | "spanId" | "name">): Span {
  return {
    parentSpanId: "",
    kind: "SPAN_KIND_INTERNAL",
    startTimeUnixNano: 0n,
    endTimeUnixNano: 0n,
    attributes: {},
    events: [],
    links: [],
    status: { code: "STATUS_CODE_UNSET", message: "" },
    traceState: "",
    droppedAttributesCount: 0,
    droppedEventsCount: 0,
    droppedLinksCount: 0,
    resource: newResource(),
    scope: newScope(),
    ...fields,
  };
}

export function isRoot(span: Span): boolean {
  return !span.parentSpanId;
}

export function operation(span: Span): string | undefined {
  const op = span.attributes["gen_ai.operation.name"];
  return typeof op === "string" ? op : undefined;
}

export function* spansOf(batch: TraceBatch): Generator<Span> {
  for (const rs of batch.resourceSpans) {
    for (const ss of rs.scopeSpans) {
      yield* ss.spans;
    }
  }
}

export function spanCount(batch: TraceBatch): number {
  let n = 0;
  for (const rs of batch.resourceSpans) for (const ss of rs.scopeSpans) n += ss.spans.length;
  return n;
}

/** Spans grouped by trace ID, in input order. */
export function traces(batch: TraceBatch): Map<string, Span[]> {
  const out = new Map<string, Span[]>();
  for (const s of spansOf(batch)) {
    const list = out.get(s.traceId);
    if (list) list.push(s);
    else out.set(s.traceId, [s]);
  }
  return out;
}

/**
 * Spans in the order an SDK exports them: by end time, children before parents.
 *
 * The rule engine is written for streaming input, where a span's descendants have been seen when
 * it ends. Offline input is replayed in this order so both modes share one code path.
 */
export function endOrder(spans: Span[]): Span[] {
  const byId = new Map(spans.map((s) => [s.spanId, s]));
  const depth = new Map<Span, number>();
  for (const s of spans) {
    const seen = new Set<string>();
    let d = 0;
    let cur = s;
    while (cur.parentSpanId && byId.has(cur.parentSpanId) && !seen.has(cur.spanId)) {
      seen.add(cur.spanId);
      cur = byId.get(cur.parentSpanId)!;
      d += 1;
    }
    depth.set(s, d);
  }
  return spans
    .map((s, i) => ({ s, i }))
    .sort((a, b) => {
      if (a.s.endTimeUnixNano !== b.s.endTimeUnixNano) {
        return a.s.endTimeUnixNano < b.s.endTimeUnixNano ? -1 : 1;
      }
      const dd = depth.get(b.s)! - depth.get(a.s)!;
      return dd !== 0 ? dd : a.i - b.i;
    })
    .map(({ s }) => s);
}
