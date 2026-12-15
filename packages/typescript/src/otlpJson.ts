/**
 * OTLP/JSON `ExportTraceServiceRequest` decoder and encoder (backlog T-01).
 *
 * Follows the OTLP JSON encoding, as the Python loader does: lowerCamelCase fields, hex IDs,
 * 64-bit integers as decimal strings, enums as names (integers accepted on input). Unknown fields
 * are ignored and missing fields take their protobuf defaults. Integers decode to `number` when
 * they are safe integers, otherwise to `bigint`; numbers encode as `intValue` when they are
 * integers, as the OpenTelemetry JS exporters do.
 */

import {
  type Attributes,
  type AttrValue,
  type Resource,
  type Scope,
  type Span,
  type TraceBatch,
  SPAN_KINDS,
  STATUS_CODES,
} from "./model.js";

export class OtlpJsonError extends Error {
  override name = "OtlpJsonError";
}

type Json = Record<string, unknown>;

function isObject(v: unknown): v is Json {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

export function decodeValue(v: unknown): AttrValue {
  if (!isObject(v) || Object.keys(v).length === 0) return null;
  if ("stringValue" in v) return String(v.stringValue);
  if ("boolValue" in v) {
    const b = v.boolValue;
    return typeof b === "boolean" ? b : String(b).toLowerCase() === "true";
  }
  if ("intValue" in v) {
    const big = BigInt(v.intValue as string | number);
    return big >= BigInt(Number.MIN_SAFE_INTEGER) && big <= BigInt(Number.MAX_SAFE_INTEGER)
      ? Number(big)
      : big;
  }
  if ("doubleValue" in v) {
    const d = v.doubleValue;
    if (typeof d === "number") return d;
    const s = String(d);
    return s === "Infinity" ? Infinity : s === "-Infinity" ? -Infinity : Number(s);
  }
  if ("arrayValue" in v) {
    const values = isObject(v.arrayValue) ? v.arrayValue.values : undefined;
    return Array.isArray(values) ? values.map(decodeValue) : [];
  }
  if ("kvlistValue" in v) {
    const values = isObject(v.kvlistValue) ? v.kvlistValue.values : undefined;
    return decodeAttributes(values);
  }
  if ("bytesValue" in v) return new Uint8Array(Buffer.from(String(v.bytesValue), "base64"));
  return null;
}

export function encodeValue(v: AttrValue | undefined): Json {
  if (typeof v === "boolean") return { boolValue: v };
  if (typeof v === "bigint") return { intValue: v.toString() };
  if (typeof v === "number") {
    if (Number.isInteger(v)) return { intValue: String(v) };
    if (Number.isNaN(v)) return { doubleValue: "NaN" };
    if (!Number.isFinite(v)) return { doubleValue: v > 0 ? "Infinity" : "-Infinity" };
    return { doubleValue: v };
  }
  if (typeof v === "string") return { stringValue: v };
  if (v instanceof Uint8Array) return { bytesValue: Buffer.from(v).toString("base64") };
  if (Array.isArray(v)) return { arrayValue: { values: v.map(encodeValue) } };
  if (v === null || v === undefined) return {};
  return { kvlistValue: { values: encodeAttributes(v) } };
}

export function decodeAttributes(items: unknown): Attributes {
  const out: Attributes = Object.create(null) as Attributes;
  if (!Array.isArray(items)) return out;
  for (const a of items) {
    if (isObject(a) && "key" in a) out[String(a.key)] = decodeValue(a.value);
  }
  return out;
}

export function encodeAttributes(attrs: Attributes): Json[] {
  return Object.entries(attrs).map(([key, value]) => ({ key, value: encodeValue(value) }));
}

function toInt(v: unknown, fallback = 0): number {
  if (v === undefined || v === null || v === "") return fallback;
  const n = Number(v);
  if (!Number.isFinite(n) || !Number.isInteger(n)) {
    throw new OtlpJsonError(`expected an integer, got ${JSON.stringify(v)}`);
  }
  return n;
}

function toNanos(v: unknown): bigint {
  if (v === undefined || v === null || v === "") return 0n;
  try {
    return BigInt(v as string | number);
  } catch {
    throw new OtlpJsonError(`expected an integer, got ${JSON.stringify(v)}`);
  }
}

const HEX = /^[0-9a-fA-F]*$/;

/** Normalise an ID to lowercase hex. Base64 IDs (protobuf JSON mapping) are converted. */
function toId(v: unknown): string {
  if (!v) return "";
  const s = String(v);
  if (HEX.test(s)) return s.toLowerCase();
  if (/^[A-Za-z0-9+/]+={0,2}$/.test(s) && s.length % 4 === 0) {
    return Buffer.from(s, "base64").toString("hex");
  }
  return s;
}

function toEnum(v: unknown, names: readonly string[], fallback: string): string {
  if (v === undefined || v === null || v === "") return fallback;
  if (typeof v === "number" || (typeof v === "string" && /^\d+$/.test(v))) {
    return names[Number(v)] ?? fallback;
  }
  return String(v);
}

function decodeResource(d: unknown, schemaUrl: unknown): Resource {
  const r = isObject(d) ? d : {};
  return {
    attributes: decodeAttributes(r.attributes),
    droppedAttributesCount: toInt(r.droppedAttributesCount),
    schemaUrl: String(schemaUrl ?? ""),
  };
}

function decodeScope(d: unknown, schemaUrl: unknown): Scope {
  const s = isObject(d) ? d : {};
  return {
    name: String(s.name ?? ""),
    version: String(s.version ?? ""),
    attributes: decodeAttributes(s.attributes),
    droppedAttributesCount: toInt(s.droppedAttributesCount),
    schemaUrl: String(schemaUrl ?? ""),
  };
}

function list(v: unknown): Json[] {
  return Array.isArray(v) ? v.filter(isObject) : [];
}

function decodeSpan(d: Json, resource: Resource, scope: Scope): Span {
  const status = isObject(d.status) ? d.status : {};
  return {
    traceId: toId(d.traceId),
    spanId: toId(d.spanId),
    parentSpanId: toId(d.parentSpanId),
    name: String(d.name ?? ""),
    kind: toEnum(d.kind, SPAN_KINDS, "SPAN_KIND_UNSPECIFIED"),
    startTimeUnixNano: toNanos(d.startTimeUnixNano),
    endTimeUnixNano: toNanos(d.endTimeUnixNano),
    attributes: decodeAttributes(d.attributes),
    events: list(d.events).map((e) => ({
      name: String(e.name ?? ""),
      timeUnixNano: toNanos(e.timeUnixNano),
      attributes: decodeAttributes(e.attributes),
      droppedAttributesCount: toInt(e.droppedAttributesCount),
    })),
    links: list(d.links).map((l) => ({
      traceId: toId(l.traceId),
      spanId: toId(l.spanId),
      traceState: String(l.traceState ?? ""),
      attributes: decodeAttributes(l.attributes),
      droppedAttributesCount: toInt(l.droppedAttributesCount),
      ...(l.flags !== undefined && l.flags !== null ? { flags: toInt(l.flags) } : {}),
    })),
    status: {
      code: toEnum(status.code, STATUS_CODES, "STATUS_CODE_UNSET"),
      message: String(status.message ?? ""),
    },
    traceState: String(d.traceState ?? ""),
    ...(d.flags !== undefined && d.flags !== null ? { flags: toInt(d.flags) } : {}),
    droppedAttributesCount: toInt(d.droppedAttributesCount),
    droppedEventsCount: toInt(d.droppedEventsCount),
    droppedLinksCount: toInt(d.droppedLinksCount),
    resource,
    scope,
  };
}

export function fromObject(data: unknown): TraceBatch {
  if (!isObject(data) || !("resourceSpans" in data)) {
    throw new OtlpJsonError("not an OTLP/JSON trace request: missing 'resourceSpans'");
  }
  const batch: TraceBatch = { resourceSpans: [] };
  for (const rs of list(data.resourceSpans)) {
    const resource = decodeResource(rs.resource, rs.schemaUrl);
    const outRs = { resource, scopeSpans: [] as TraceBatch["resourceSpans"][number]["scopeSpans"], schemaUrl: resource.schemaUrl };
    const scopeSpans = rs.scopeSpans ?? rs.instrumentationLibrarySpans;
    for (const ss of list(scopeSpans)) {
      const scope = decodeScope(ss.scope ?? ss.instrumentationLibrary, ss.schemaUrl);
      const spans: Span[] = [];
      for (const sp of Array.isArray(ss.spans) ? ss.spans : []) {
        if (!isObject(sp)) throw new OtlpJsonError("span entries must be objects");
        spans.push(decodeSpan(sp, resource, scope));
      }
      outRs.scopeSpans.push({ scope, spans, schemaUrl: scope.schemaUrl });
    }
    batch.resourceSpans.push(outRs);
  }
  return batch;
}

/** Parse OTLP/JSON text. JSON Lines (one request per line, as the Collector file exporter writes) is merged. */
export function parse(text: string): TraceBatch {
  try {
    return fromObject(JSON.parse(text));
  } catch (e) {
    if (!(e instanceof SyntaxError)) throw e;
    const lines = text.split(/\r?\n/).filter((l) => l.trim());
    if (lines.length < 2) throw new OtlpJsonError(`invalid JSON: ${e.message}`);
    const merged: TraceBatch = { resourceSpans: [] };
    for (const line of lines) {
      try {
        merged.resourceSpans.push(...fromObject(JSON.parse(line)).resourceSpans);
      } catch (inner) {
        if (inner instanceof SyntaxError) throw new OtlpJsonError(`invalid JSON: ${inner.message}`);
        throw inner;
      }
    }
    return merged;
  }
}

function encodeResource(r: Resource): Json {
  return {
    attributes: encodeAttributes(r.attributes),
    ...(r.droppedAttributesCount ? { droppedAttributesCount: r.droppedAttributesCount } : {}),
  };
}

function encodeScope(s: Scope): Json {
  return {
    name: s.name,
    ...(s.version ? { version: s.version } : {}),
    ...(Object.keys(s.attributes).length ? { attributes: encodeAttributes(s.attributes) } : {}),
    ...(s.droppedAttributesCount ? { droppedAttributesCount: s.droppedAttributesCount } : {}),
  };
}

export function encodeSpan(s: Span): Json {
  const out: Json = {
    traceId: s.traceId,
    spanId: s.spanId,
    name: s.name,
    kind: s.kind,
    startTimeUnixNano: s.startTimeUnixNano.toString(),
    endTimeUnixNano: s.endTimeUnixNano.toString(),
  };
  if (s.parentSpanId) out.parentSpanId = s.parentSpanId;
  if (s.traceState) out.traceState = s.traceState;
  if (s.flags !== undefined) out.flags = s.flags;
  if (Object.keys(s.attributes).length) out.attributes = encodeAttributes(s.attributes);
  if (s.events.length) {
    out.events = s.events.map((e) => ({
      name: e.name,
      timeUnixNano: e.timeUnixNano.toString(),
      ...(Object.keys(e.attributes).length ? { attributes: encodeAttributes(e.attributes) } : {}),
      ...(e.droppedAttributesCount ? { droppedAttributesCount: e.droppedAttributesCount } : {}),
    }));
  }
  if (s.links.length) {
    out.links = s.links.map((l) => ({
      traceId: l.traceId,
      spanId: l.spanId,
      ...(l.traceState ? { traceState: l.traceState } : {}),
      ...(Object.keys(l.attributes).length ? { attributes: encodeAttributes(l.attributes) } : {}),
      ...(l.flags !== undefined ? { flags: l.flags } : {}),
    }));
  }
  const status: Json = {};
  if (s.status.code !== "STATUS_CODE_UNSET") status.code = s.status.code;
  if (s.status.message) status.message = s.status.message;
  out.status = status;
  if (s.droppedAttributesCount) out.droppedAttributesCount = s.droppedAttributesCount;
  if (s.droppedEventsCount) out.droppedEventsCount = s.droppedEventsCount;
  if (s.droppedLinksCount) out.droppedLinksCount = s.droppedLinksCount;
  return out;
}

export function toObject(batch: TraceBatch): Json {
  return {
    resourceSpans: batch.resourceSpans.map((rs) => ({
      resource: encodeResource(rs.resource),
      ...(rs.schemaUrl ? { schemaUrl: rs.schemaUrl } : {}),
      scopeSpans: rs.scopeSpans.map((ss) => ({
        scope: encodeScope(ss.scope),
        ...(ss.schemaUrl ? { schemaUrl: ss.schemaUrl } : {}),
        spans: ss.spans.map(encodeSpan),
      })),
    })),
  };
}

export function stringify(batch: TraceBatch, indent: number | undefined = 2): string {
  return JSON.stringify(toObject(batch), null, indent) + "\n";
}
