/**
 * agentic-observability-aws TypeScript SDK.
 *
 * Reconciles agent telemetry to semantic-conventions-genai v0.1.0, enriches it and redacts it,
 * driven by the same versioned mapping files as the Python SDK (ADR-0003).
 */

export const VERSION = "0.6.0";

export * from "./model.js";
export * as otlpJson from "./otlpJson.js";
export { OtlpJsonError } from "./otlpJson.js";
export {
  type MappingFile,
  type Rule,
  MappingError,
  loadMapping,
  loadMappingFile,
  parseMapping,
} from "./mapping.js";
export {
  type Change,
  type Finding,
  type Severity,
  Report,
  RuleEngine,
  TraceState,
  TraceStateStore,
} from "./engine.js";
export { fingerprint, TOOL_CALL_FINGERPRINT } from "./enrich.js";
export {
  type Detector,
  type RedactionPolicy,
  BUILTIN_DETECTORS,
  DEFAULT_CONTENT_ATTRIBUTES,
  DEFAULT_CONTENT_EVENTS,
  DEFAULT_CONTENT_EVENT_KEYS,
  DEFAULT_POLICY,
  Redactor,
  mask,
} from "./redactor.js";
export { Pipeline, type PipelineConfig } from "./pipeline.js";
export {
  type ConfigureResult,
  ConfigurationError,
  ReconcilingSpanExporter,
  configure,
  reconcilingSpanProcessor,
} from "./exporter.js";
export {
  DEFAULT_MAPPING,
  ENV_VAR as SPECIFICATIONS_ENV_VAR,
  specificationsDir,
} from "./specs.js";
export {
  type BehaviorOptions,
  DEFAULT_BEHAVIOR_OPTIONS,
  BEHAVIOR_FLAG,
  analyzeBehavior,
  annotateBehavior,
  profileTrace,
  reconstructTrace,
} from "./behavior.js";
export {
  type Experiment,
  type ExperimentWindow,
  type ResilienceOptions,
  DEFAULT_RESILIENCE_OPTIONS,
  EXPERIMENT_PREFIX,
  parseExperiment,
  annotateExperiment,
  compareExperiment,
} from "./resilience.js";
export {
  type ReliabilityConfig,
  parseReliabilityConfig,
  sliCounters,
  evaluateGate,
  emitSliCounters,
  applicationSignalsSlo,
} from "./reliability.js";
