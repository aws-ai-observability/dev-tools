/**
 * Redactor for span attributes, events and exception stack traces (backlog T-04, ADR-0004).
 *
 * A port of the Python `processors.redactor`, with the same defaults and detectors:
 *
 * - **By name**: content attributes and content events are removed (default), masked, or kept.
 * - **By pattern**: every remaining string value is scanned with the detectors and matches are
 *   masked. Exception stack traces are scanned too, and their file paths cut to the basename.
 *
 * If redacting a span throws, the span is kept but all span attributes, link attributes, status text and events are
 * dropped (fail closed).
 */

import type { AttrValue, Span, SpanEvent } from "./model.js";
import type { Report } from "./engine.js";

export const REDACT_RULE = "redact";

export const DEFAULT_CONTENT_ATTRIBUTES: readonly string[] = [
  // semantic-conventions-genai v0.1.0
  "gen_ai.input.messages",
  "gen_ai.output.messages",
  "gen_ai.system_instructions",
  "gen_ai.tool.call.arguments",
  "gen_ai.tool.call.result",
  "gen_ai.retrieval.documents",
  // pre-v0.1.0 and OpenLLMetry-style indexed content
  "gen_ai.prompt",
  "gen_ai.completion",
  "gen_ai.prompt.*",
  "gen_ai.completion.*",
  // OpenInference
  "input.value",
  "output.value",
  "llm.input_messages.*",
  "llm.output_messages.*",
];

export const DEFAULT_CONTENT_EVENTS: readonly string[] = [
  "gen_ai.*.message", // Strands default mode: system, user, assistant, tool
  "gen_ai.choice",
  "gen_ai.client.inference.operation.details", // Strands latest-conventions mode
  "gen_ai.content.prompt",
  "gen_ai.content.completion",
];

export const DEFAULT_CONTENT_EVENT_KEYS: readonly string[] = [
  "content",
  "message",
  "tool.result",
  "gen_ai.input.messages",
  "gen_ai.output.messages",
  "gen_ai.system_instructions",
  "gen_ai.prompt",
  "gen_ai.completion",
];

export interface Detector {
  name: string;
  pattern: RegExp;
  /** Which group is the sensitive part. 0 masks the whole match. */
  group?: number;
  check?: (candidate: string) => boolean;
}

function mixedCaseAndDigit(s: string): boolean {
  return /[A-Z]/.test(s) && /[a-z]/.test(s) && /[0-9]/.test(s);
}

export const BUILTIN_DETECTORS: Readonly<Record<string, Detector>> = Object.fromEntries(
  (
    [
      {
        name: "private_key",
        pattern: /-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----/dg,
      },
      { name: "aws_access_key_id", pattern: /\b(?:AKIA|ASIA|ABIA|ACCA)[A-Z0-9]{16}\b/dg },
      {
        name: "aws_secret_access_key",
        pattern: /(?<![A-Za-z0-9/+=])[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+=])/dg,
        check: mixedCaseAndDigit,
      },
      {
        name: "jwt",
        pattern: /\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}/dg,
      },
      { name: "bearer_token", pattern: /\bbearer\s+([A-Za-z0-9\-._~+/]{8,}=*)/dgi, group: 1 },
      {
        name: "authorization_value",
        pattern:
          /\b(?:authorization|x-api-key|api[_-]?key|access[_-]?token|secret[_-]?key|password)["']?\s*[:=]\s*["']?((?:basic|bearer)\s+)?([^\s"',;}]{4,})/dgi,
        group: 2,
      },
      {
        name: "email",
        pattern: /\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b/dg,
      },
    ] satisfies Detector[]
  ).map((d) => [d.name, d]),
);

export function customDetector(name: string, regex: string): Detector {
  return { name, pattern: new RegExp(regex, "dg") };
}

function find(d: Detector, text: string): [number, number][] {
  const out: [number, number][] = [];
  const group = d.group ?? 0;
  d.pattern.lastIndex = 0;
  for (const m of text.matchAll(d.pattern)) {
    const candidate = m[group];
    const span = m.indices?.[group];
    if (candidate && span && (!d.check || d.check(candidate))) out.push([span[0], span[1]]);
  }
  return out;
}

/** Non-overlapping matches, earliest first; earlier detectors win on overlap. */
export function findAll(text: string, detectors: readonly Detector[]): [number, number, string][] {
  const hits: [number, number, string][] = [];
  for (const d of detectors) {
    for (const [start, end] of find(d, text)) {
      if (!hits.some(([s, e]) => start < e && s < end)) hits.push([start, end, d.name]);
    }
  }
  return hits.sort((a, b) => a[0] - b[0] || a[1] - b[1] || (a[2] < b[2] ? -1 : 1));
}

/** Replace every match with `template` (`{detector}` → detector name). */
export function mask(
  text: string,
  detectors: readonly Detector[],
  template: string,
): [string, string[]] {
  const hits = findAll(text, detectors);
  if (!hits.length) return [text, []];
  let out = "";
  let pos = 0;
  for (const [start, end, name] of hits) {
    out += text.slice(pos, start) + template.replaceAll("{detector}", name);
    pos = end;
  }
  return [out + text.slice(pos), hits.map(([, , n]) => n)];
}

export interface RedactionPolicy {
  content?: "remove" | "mask" | "keep";
  contentAttributes?: readonly string[];
  contentEvents?: readonly string[];
  contentEventKeys?: readonly string[];
  detectors?: readonly string[];
  customPatterns?: Readonly<Record<string, string>>;
  stacktracePaths?: "basename" | "keep";
  placeholder?: string;
  contentPlaceholder?: string;
}

export const DEFAULT_POLICY: Readonly<RedactionPolicy> = Object.freeze({});

/** An fnmatch-style glob (`*`, `?`, `[...]`) as an anchored RegExp. */
export function globToRegExp(pattern: string): RegExp {
  let out = "";
  for (let i = 0; i < pattern.length; i++) {
    const c = pattern[i]!;
    if (c === "*") out += "[\\s\\S]*";
    else if (c === "?") out += "[\\s\\S]";
    else if (c === "[") {
      const close = pattern.indexOf("]", i + 2);
      if (close < 0) {
        out += "\\[";
        continue;
      }
      let cls = pattern.slice(i + 1, close).replaceAll("\\", "\\\\");
      if (cls.startsWith("!")) cls = "^" + cls.slice(1);
      out += `[${cls}]`;
      i = close;
    } else out += c.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&");
  }
  return new RegExp(`^${out}$`);
}

class NamePatterns {
  private exact: Set<string>;
  private globs: RegExp[];
  private cache = new Map<string, boolean>();

  constructor(patterns: readonly string[]) {
    this.exact = new Set(patterns.filter((p) => !/[*?[]/.test(p)));
    this.globs = patterns.filter((p) => !this.exact.has(p)).map(globToRegExp);
  }

  matches(name: string): boolean {
    let hit = this.cache.get(name);
    if (hit === undefined) {
      hit = this.exact.has(name) || this.globs.some((g) => g.test(name));
      if (this.cache.size < 4096) this.cache.set(name, hit);
    }
    return hit;
  }
}

const STACKTRACE_KEYS = new Set(["exception.stacktrace"]);
const FILE_PATH = /File "([^"]+)"/g;
const ABS_PATH = /(?:(?<=\s)|^)(?:[A-Za-z]:\\|\/)(?:[^\s"':]+[/\\])+([^\s"'/\\:]+)/g;

function basename(path: string): string {
  const parts = path.split(/[/\\]/);
  return parts[parts.length - 1]!;
}

type Stats = Map<string, number>;

function bump(stats: Stats, key: string): void {
  stats.set(key, (stats.get(key) ?? 0) + 1);
}

export class Redactor {
  readonly policy: Required<RedactionPolicy>;
  readonly detectors: readonly Detector[];
  failures = 0;
  private contentAttrs: NamePatterns;
  private contentEvents: NamePatterns;
  private contentKeys: Set<string>;

  constructor(policy: RedactionPolicy = DEFAULT_POLICY) {
    this.policy = {
      content: policy.content ?? "remove",
      contentAttributes: policy.contentAttributes ?? DEFAULT_CONTENT_ATTRIBUTES,
      contentEvents: policy.contentEvents ?? DEFAULT_CONTENT_EVENTS,
      contentEventKeys: policy.contentEventKeys ?? DEFAULT_CONTENT_EVENT_KEYS,
      detectors: policy.detectors ?? Object.keys(BUILTIN_DETECTORS),
      customPatterns: policy.customPatterns ?? {},
      stacktracePaths: policy.stacktracePaths ?? "basename",
      placeholder: policy.placeholder ?? "[REDACTED:{detector}]",
      contentPlaceholder: policy.contentPlaceholder ?? "[REDACTED]",
    };
    const unknown = this.policy.detectors.filter((n) => !(n in BUILTIN_DETECTORS));
    if (unknown.length) throw new Error(`unknown detectors: ${unknown.sort().join(", ")}`);
    this.detectors = [
      ...this.policy.detectors.map((n) => BUILTIN_DETECTORS[n]!),
      ...Object.entries(this.policy.customPatterns).map(([n, rx]) => customDetector(n, rx)),
    ];
    this.contentAttrs = new NamePatterns(this.policy.contentAttributes);
    this.contentEvents = new NamePatterns(this.policy.contentEvents);
    this.contentKeys = new Set(this.policy.contentEventKeys);
  }

  redact(span: Span, report?: Report): void {
    const stats: Stats = new Map();
    try {
      this.redactSpan(span, stats);
    } catch {
      // Fail closed: never let content through because a rule broke.
      span.events = [];
      span.attributes = {};
      span.status.message = "";
      for (const link of span.links) link.attributes = {};
      bump(stats, "failures");
      this.failures += 1;
    }
    if (report && stats.size) {
      const detail = Object.fromEntries([...stats.entries()].sort(([a], [b]) => (a < b ? -1 : 1)));
      report.change(REDACT_RULE, "redact", span, detail);
    }
  }

  private scan(value: AttrValue, stats: Stats): AttrValue {
    if (typeof value === "string") {
      const [masked, names] = mask(value, this.detectors, this.policy.placeholder);
      for (const n of names) bump(stats, `masked.${n}`);
      return masked;
    }
    if (Array.isArray(value)) return value.map((v) => this.scan(v, stats));
    if (value !== null && typeof value === "object" && !(value instanceof Uint8Array)) {
      return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, this.scan(v, stats)]));
    }
    return value;
  }

  private stacktrace(value: AttrValue, stats: Stats): AttrValue {
    if (typeof value !== "string") return this.scan(value, stats);
    let v = value;
    if (this.policy.stacktracePaths === "basename") {
      v = v.replace(FILE_PATH, (_m, p: string) => `File "${basename(p)}"`);
      v = v.replace(ABS_PATH, (_m, name: string) => name);
    }
    return this.scan(v, stats);
  }

  private redactSpan(span: Span, stats: Stats): void {
    const mode = this.policy.content;
    const attrs = span.attributes;
    for (const key of Object.keys(attrs)) {
      if (this.contentAttrs.matches(key) && mode !== "keep") {
        if (mode === "remove") {
          delete attrs[key];
          bump(stats, "attributes_removed");
        } else {
          attrs[key] = this.policy.contentPlaceholder;
          bump(stats, "attributes_masked");
        }
      } else {
        attrs[key] = this.scan(attrs[key]!, stats);
      }
    }

    const events: SpanEvent[] = [];
    for (const ev of span.events) {
      const isContent = this.contentEvents.matches(ev.name);
      if (isContent && mode === "remove") {
        bump(stats, "events_removed");
        continue;
      }
      for (const key of Object.keys(ev.attributes)) {
        if ((isContent || this.contentKeys.has(key)) && mode !== "keep") {
          ev.attributes[key] = this.policy.contentPlaceholder;
          bump(stats, "event_attributes_masked");
        } else if (STACKTRACE_KEYS.has(key)) {
          ev.attributes[key] = this.stacktrace(ev.attributes[key]!, stats);
        } else {
          ev.attributes[key] = this.scan(ev.attributes[key]!, stats);
        }
      }
      events.push(ev);
    }
    span.events = events;

    if (span.status.message) span.status.message = this.scan(span.status.message, stats) as string;
    for (const link of span.links) {
      for (const key of Object.keys(link.attributes)) {
        link.attributes[key] = this.scan(link.attributes[key]!, stats);
      }
    }
  }
}
