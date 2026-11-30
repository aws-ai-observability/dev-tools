/**
 * Root `session.id` enrichment (V-11) and content-free tool-argument fingerprints (V-16), ported
 * from the Python `processors.enricher.session` and `.fingerprint`.
 */

import { createHash } from "node:crypto";
import { type AttrValue, type Span, isRoot, operation } from "./model.js";
import type { Report, TraceState } from "./engine.js";

export const SESSION_RULE = "enrich-root-session-id";
export const FINGERPRINT_RULE = "fingerprint-tool-arguments";
export const SESSION_ID = "session.id";
export const TOOL_CALL_FINGERPRINT = "agentic_observability_aws.tool.call.fingerprint";

/** Remember the trace's session ID; the first `invoke_agent` span that carries one wins. */
export function observeSession(span: Span, state: TraceState): void {
  const value = span.attributes[SESSION_ID];
  if (typeof value !== "string" || !value) return;
  const isAgent = operation(span) === "invoke_agent";
  if (state.sessionId === undefined || (isAgent && !state.sessionFromAgent)) {
    state.sessionId = value;
    state.sessionFromAgent = isAgent;
  }
}

/** Copy the trace's session ID onto a root span without one. Roots end last. */
export function enrichSession(span: Span, state: TraceState, report?: Report): void {
  if (isRoot(span) && !(SESSION_ID in span.attributes) && state.sessionId) {
    span.attributes[SESSION_ID] = state.sessionId;
    report?.change(SESSION_RULE, "set", span, { attribute: SESSION_ID });
  }
}

function toolArguments(span: Span): AttrValue | undefined {
  const args = span.attributes["gen_ai.tool.call.arguments"];
  if (args !== undefined && args !== null) return args;
  for (const e of span.events) {
    if (e.name === "gen_ai.tool.message" && "content" in e.attributes) return e.attributes.content;
  }
  return undefined;
}

/**
 * Python `json.dumps(value, sort_keys=True)` for attribute values, so a fingerprint is the same
 * whichever SDK computed it.
 */
export function pythonJson(v: AttrValue | undefined): string {
  if (v === null || v === undefined) return "null";
  if (typeof v === "boolean") return v ? "true" : "false";
  if (typeof v === "bigint") return v.toString();
  if (typeof v === "number") {
    if (Number.isNaN(v)) return "NaN";
    if (!Number.isFinite(v)) return v > 0 ? "Infinity" : "-Infinity";
    return String(v);
  }
  if (typeof v === "string") return pythonString(v);
  if (v instanceof Uint8Array) return pythonString(`b'${Buffer.from(v).toString("latin1")}'`);
  if (Array.isArray(v)) return "[" + v.map(pythonJson).join(", ") + "]";
  const keys = Object.keys(v).sort();
  return "{" + keys.map((k) => `${pythonString(k)}: ${pythonJson(v[k])}`).join(", ") + "}";
}

function pythonString(s: string): string {
  let out = '"';
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    const ch = s[i]!;
    if (ch === '"') out += '\\"';
    else if (ch === "\\") out += "\\\\";
    else if (ch === "\n") out += "\\n";
    else if (ch === "\r") out += "\\r";
    else if (ch === "\t") out += "\\t";
    else if (ch === "\b") out += "\\b";
    else if (ch === "\f") out += "\\f";
    else if (c < 0x20 || c > 0x7e) out += "\\u" + c.toString(16).padStart(4, "0");
    else out += ch;
  }
  return out + '"';
}

/** The fingerprint of a tool span: computed from its arguments, or the one stored earlier. */
export function fingerprint(span: Span): string | undefined {
  if (operation(span) !== "execute_tool") return undefined;
  const args = toolArguments(span);
  if (args === undefined || args === null) {
    const stored = span.attributes[TOOL_CALL_FINGERPRINT];
    return typeof stored === "string" ? stored : undefined;
  }
  const text = typeof args === "string" ? args : pythonJson(args);
  return createHash("sha256").update(text, "utf8").digest("hex").slice(0, 16);
}

export function enrichFingerprint(span: Span, report?: Report): string | undefined {
  const digest = fingerprint(span);
  if (digest !== undefined && span.attributes[TOOL_CALL_FINGERPRINT] !== digest) {
    span.attributes[TOOL_CALL_FINGERPRINT] = digest;
    report?.change(FINGERPRINT_RULE, "set", span, { attribute: TOOL_CALL_FINGERPRINT });
  }
  return digest;
}
