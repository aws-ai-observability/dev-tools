/**
 * Rule engine for `rename`, `remove`, `provider_fixup` and `usage_rollup` (backlog T-03).
 *
 * A port of the Python `processors.normalizer.engine`, driven by the same mapping files. Spans are
 * processed one at a time in end order (children before parents). Cross-span rules read a
 * per-trace `TraceState` built from the spans already seen, so the same engine serves the
 * streaming exporter and offline batches.
 */

import { type Span, type Scope, operation } from "./model.js";
import {
  type MappingFile,
  type ProviderFixupRule,
  type RemoveRule,
  type RenameRule,
  type Rule,
  type UsageRollupRule,
  sourceNames,
  verifiedVersion,
} from "./mapping.js";

export type Severity = "info" | "warning" | "error";

export interface Finding {
  code: string;
  severity: Severity;
  check: string;
  message: string;
  traceId?: string;
  spanId?: string;
  spanName?: string;
  context?: Record<string, unknown>;
}

/** One modification made to a span. Never carries attribute values that may be content. */
export interface Change {
  rule: string;
  action: string;
  traceId: string;
  spanId: string;
  spanName: string;
  detail?: Record<string, unknown>;
}

export class Report {
  changes: Change[] = [];
  findings: Finding[] = [];

  change(rule: string, action: string, span: Span, detail: Record<string, unknown> = {}): void {
    this.changes.push({
      rule,
      action,
      traceId: span.traceId,
      spanId: span.spanId,
      spanName: span.name,
      ...(Object.keys(detail).length ? { detail } : {}),
    });
  }
}

/** What the engine has learned about one trace from the spans seen so far. */
export class TraceState {
  /** rule id → span IDs that have a qualifying descendant (`usage_rollup`). */
  marked = new Map<string, Set<string>>();
  /** span ID → provider named by one of its children (`provider_fixup`). */
  childProvider = new Map<string, string>();
  sessionId: string | undefined;
  sessionFromAgent = false;
}

/** Bounded LRU of per-trace state. Evicting a trace only weakens cross-span rules for it. */
export class TraceStateStore {
  private states = new Map<string, TraceState>();
  constructor(readonly maxTraces = 10_000) {
    if (!Number.isSafeInteger(maxTraces) || maxTraces < 1) {
      throw new RangeError("maxTraces must be a positive safe integer");
    }
  }

  get(traceId: string): TraceState {
    let st = this.states.get(traceId);
    if (st) {
      this.states.delete(traceId);
      this.states.set(traceId, st);
      return st;
    }
    st = new TraceState();
    this.states.set(traceId, st);
    if (this.states.size > this.maxTraces) {
      const oldest = this.states.keys().next().value as string;
      this.states.delete(oldest);
    }
    return st;
  }

  discard(traceId: string): void {
    this.states.delete(traceId);
  }

  get size(): number {
    return this.states.size;
  }
}

const CHECK = "normalize";

function matches(span: Span, attribute: string, equals: unknown): boolean {
  return span.attributes[attribute] === equals;
}

export class RuleEngine {
  private sourceCache = new Map<string, string | null>();
  private reportedVersions = new Set<string>();
  private frameworkProviders: Set<string>;
  private modelPatterns = new Map<object, RegExp>();
  private ruleSources = new Map<Rule, Set<string>>();

  constructor(readonly mapping: MappingFile) {
    this.frameworkProviders = new Set(
      mapping.rules
        .filter((r): r is ProviderFixupRule => r.action === "provider_fixup")
        .map((r) => String(r.when.equals)),
    );
    for (const r of mapping.rules) {
      this.ruleSources.set(r, sourceNames(r));
      if (r.action === "provider_fixup") {
        for (const d of r.derive ?? []) {
          if (d.from === "request_model") this.modelPatterns.set(d, new RegExp(d.matches));
        }
      }
    }
  }

  sourceOf(scope: Scope): string | null {
    const name = scope.name;
    if (!this.sourceCache.has(name)) {
      let found: string | null = null;
      for (const [source, spec] of Object.entries(this.mapping.sources)) {
        if (spec.scope_name_prefixes.some((p) => name.startsWith(p))) {
          found = source;
          break;
        }
      }
      this.sourceCache.set(name, found);
    }
    return this.sourceCache.get(name)!;
  }

  private checkVersion(source: string, span: Span, report?: Report): void {
    const version = span.scope.version;
    const key = `${source}\u0000${version}`;
    if (!version || !report || this.reportedVersions.has(key)) return;
    this.reportedVersions.add(key);
    const verified = new Set<string>();
    for (const r of this.mapping.rules) {
      const v = verifiedVersion(r, source);
      if (v !== undefined) verified.add(v);
    }
    if (!verified.has(version)) {
      report.findings.push({
        code: "MAPPING-VERSION-UNVERIFIED",
        severity: "info",
        check: CHECK,
        message:
          `${source} ${version} is not a version the ${this.mapping.target} rules were ` +
          `verified against (${[...verified].sort().join(", ")}); rules applied anyway`,
        traceId: span.traceId,
        spanId: span.spanId,
        spanName: span.name,
        context: { source, version },
      });
    }
  }

  apply(span: Span, state: TraceState, report?: Report): void {
    const source = this.sourceOf(span.scope);
    if (source !== null) {
      this.checkVersion(source, span, report);
      for (const rule of this.mapping.rules) {
        if (!this.ruleSources.get(rule)!.has(source)) continue;
        switch (rule.action) {
          case "rename":
            this.rename(rule, span, report);
            break;
          case "remove":
            this.remove(rule, span, report);
            break;
          case "provider_fixup":
            this.providerFixup(rule, span, state, report);
            break;
          case "usage_rollup":
            this.usageRollup(rule, span, state, report);
            break;
        }
      }
    }
    this.observe(span, state);
  }

  /** Record what later (ancestor) spans of this trace need to know about this span. */
  private observe(span: Span, state: TraceState): void {
    const parent = span.parentSpanId;
    if (!parent) return;
    for (const rule of this.mapping.rules) {
      if (rule.action !== "usage_rollup") continue;
      let marked = state.marked.get(rule.id);
      if (!marked) {
        marked = new Set();
        state.marked.set(rule.id, marked);
      }
      const prefix = rule.usage_prefix ?? "gen_ai.usage.";
      const carries =
        matches(span, rule.descendant.attribute, rule.descendant.equals) &&
        Object.keys(span.attributes).some((k) => k.startsWith(prefix));
      if (carries || marked.has(span.spanId)) marked.add(parent);
    }
    const provider = span.attributes["gen_ai.provider.name"];
    if (typeof provider === "string" && provider && !this.frameworkProviders.has(provider)) {
      if (!state.childProvider.has(parent)) state.childProvider.set(parent, provider);
    }
  }

  private rename(rule: RenameRule, span: Span, report?: Report): void {
    const attrs = span.attributes;
    if (!(rule.from in attrs)) return;
    const value = attrs[rule.from]!;
    delete attrs[rule.from];
    const onConflict = rule.on_conflict ?? "keep_target";
    const conflict = rule.to in attrs;
    const differs = conflict && !sameValue(attrs[rule.to]!, value);
    if (!conflict || onConflict === "keep_source") attrs[rule.to] = value;
    if (report) {
      const detail: Record<string, unknown> = { from: rule.from, to: rule.to };
      if (conflict) detail.conflict = onConflict + (differs ? " (values differed)" : "");
      report.change(rule.id, "rename", span, detail);
    }
  }

  private remove(rule: RemoveRule, span: Span, report?: Report): void {
    const removed = rule.attributes.filter((a) => a in span.attributes);
    for (const a of removed) delete span.attributes[a];
    if (removed.length && report) report.change(rule.id, "remove", span, { attributes: removed });
  }

  private providerFixup(
    rule: ProviderFixupRule,
    span: Span,
    state: TraceState,
    report?: Report,
  ): void {
    const attrs = span.attributes;
    const key = rule.when.attribute;
    if (!matches(span, key, rule.when.equals)) return;
    const original = attrs[key];
    const modelOps = rule.model_operations ?? ["chat"];
    const op = operation(span);
    if (op === undefined || !modelOps.includes(op)) {
      delete attrs[key];
      report?.change(rule.id, "remove", span, { attribute: key, value: original });
      return;
    }
    const [provider, via] = this.derive(rule, span, state);
    if (provider !== undefined) {
      attrs[key] = provider;
      report?.change(rule.id, "replace", span, { attribute: key, value: provider, via });
      return;
    }
    delete attrs[key];
    if (report) {
      report.change(rule.id, "remove", span, { attribute: key, value: original });
      report.findings.push({
        code: "GENAI-PROVIDER-UNKNOWN",
        severity: "warning",
        check: CHECK,
        message:
          `${key}=${JSON.stringify(original)} names the framework, and the model provider ` +
          "could not be derived; the attribute was removed",
        traceId: span.traceId,
        spanId: span.spanId,
        spanName: span.name,
        context: { rule: rule.id, request_model: attrs["gen_ai.request.model"] ?? null },
      });
    }
  }

  private derive(
    rule: ProviderFixupRule,
    span: Span,
    state: TraceState,
  ): [string | undefined, string] {
    for (const d of rule.derive ?? []) {
      if (d.from === "child_provider") {
        const p = state.childProvider.get(span.spanId);
        if (p) return [p, "child_provider"];
      } else {
        const model = span.attributes["gen_ai.request.model"];
        if (typeof model === "string" && this.modelPatterns.get(d)!.test(model)) {
          return [d.provider, "request_model"];
        }
      }
    }
    return [undefined, ""];
  }

  private usageRollup(
    rule: UsageRollupRule,
    span: Span,
    state: TraceState,
    report?: Report,
  ): void {
    if (!matches(span, rule.span.attribute, rule.span.equals)) return;
    if (!state.marked.get(rule.id)?.has(span.spanId)) return;
    const usage = rule.usage_prefix ?? "gen_ai.usage.";
    const rollup = rule.rollup_prefix ?? "agentic_observability_aws.rollup.usage.";
    const attrs = span.attributes;
    const moved = Object.keys(attrs).filter((k) => k.startsWith(usage));
    for (const k of moved) {
      const target = rollup + k.slice(usage.length);
      const value = attrs[k]!;
      delete attrs[k];
      if (!(target in attrs)) attrs[target] = value;
    }
    if (moved.length && report) report.change(rule.id, "usage_rollup", span, { attributes: moved });
  }
}

function sameValue(a: unknown, b: unknown): boolean {
  return JSON.stringify(a, replacer) === JSON.stringify(b, replacer);
}

function replacer(_k: string, v: unknown): unknown {
  return typeof v === "bigint" ? v.toString() : v;
}
