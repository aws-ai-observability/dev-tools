/**
 * normalize → enrich → fingerprint → redact, for one span at a time or for a whole batch.
 *
 * The same order as the Python pipeline: the tool-argument fingerprint reads arguments, so it runs
 * before redaction removes them. Error classes, failure categories and cost estimates run in the
 * Python SDK and CLI; the TypeScript SDK leaves those attributes untouched.
 */

import { type Span, type TraceBatch, endOrder, isRoot, traces } from "./model.js";
import { type MappingFile, loadMapping } from "./mapping.js";
import { Report, RuleEngine, TraceState, TraceStateStore } from "./engine.js";
import { enrichFingerprint, enrichSession, fingerprint, observeSession } from "./enrich.js";
import { DEFAULT_POLICY, type RedactionPolicy, Redactor } from "./redactor.js";
import { DEFAULT_MAPPING } from "./specs.js";

export interface PipelineConfig {
  /** Mapping profile name, path, or an already-loaded mapping. */
  mapping?: string | MappingFile;
  normalize?: boolean;
  /** Copy `session.id` onto root spans that lack it (V-11). */
  enrichSession?: boolean;
  /** Keep a content-free fingerprint of tool arguments through redaction (V-16). */
  fingerprintTools?: boolean;
  /** `null` disables redaction. The default policy removes content (ADR-0004). */
  redaction?: RedactionPolicy | null;
  maxTraces?: number;
  /** Called when a stage throws; the span is still redacted. */
  onError?: (stage: "normalize" | "enrich", error: unknown) => void;
}

export class Pipeline {
  readonly mapping: MappingFile;
  readonly engine: RuleEngine;
  readonly redactor: Redactor | null;
  readonly states: TraceStateStore;
  normalizeFailures = 0;
  enrichFailures = 0;
  private readonly config: Required<Omit<PipelineConfig, "mapping" | "redaction" | "onError">> &
    Pick<PipelineConfig, "onError">;

  constructor(config: PipelineConfig = {}) {
    const mapping = config.mapping ?? DEFAULT_MAPPING;
    this.mapping = typeof mapping === "string" ? loadMapping(mapping) : mapping;
    this.engine = new RuleEngine(this.mapping);
    const redaction = config.redaction === undefined ? DEFAULT_POLICY : config.redaction;
    this.redactor = redaction === null ? null : new Redactor(redaction);
    this.config = {
      normalize: config.normalize ?? true,
      enrichSession: config.enrichSession ?? true,
      fingerprintTools: config.fingerprintTools ?? true,
      maxTraces: config.maxTraces ?? 10_000,
      onError: config.onError,
    };
    this.states = new TraceStateStore(this.config.maxTraces);
  }

  private process(span: Span, state: TraceState, report?: Report): void {
    if (this.config.normalize) {
      try {
        this.engine.apply(span, state, report);
      } catch (e) {
        // Normalization is best effort; redaction below must still run.
        this.normalizeFailures += 1;
        this.config.onError?.("normalize", e);
      }
    }
    try {
      if (this.config.enrichSession) {
        enrichSession(span, state, report);
        observeSession(span, state);
      }
      if (this.config.fingerprintTools) enrichFingerprint(span, report);
      else fingerprint(span);
    } catch (e) {
      this.enrichFailures += 1;
      this.config.onError?.("enrich", e);
    }
    this.redactor?.redact(span, report);
  }

  /** Streaming: `span` has just ended. State for its trace is kept until its root ends. */
  processSpan(span: Span, report?: Report): void {
    this.process(span, this.states.get(span.traceId), report);
    if (isRoot(span)) this.states.discard(span.traceId);
  }

  /** Offline: modifies `batch` in place and returns it. */
  processBatch(batch: TraceBatch, report?: Report): TraceBatch {
    for (const spans of traces(batch).values()) {
      const state = new TraceState();
      for (const span of endOrder(spans)) this.process(span, state, report);
    }
    return batch;
  }
}
