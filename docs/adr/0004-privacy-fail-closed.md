# ADR-0004: Redaction covers attributes, events and stack traces, and fails closed

Status: Accepted. Date: 2026-11-27.

## Context
Fixtures show Strands 1.68.0 records prompts, completions and tool results with **no opt-in**: in
span events in default mode, and in `gen_ai.tool.call.arguments` / `.result` attributes in
latest-conventions mode. Tool failures add `exception.stacktrace` events. ADOT's
`AWS_REDACT_SPAN_ATTRIBUTES` replaces span attributes by name. CloudWatch Omni does not detect or
redact PII, and CloudWatch Logs data protection applies to log groups, not traces.

## Decision
- The redactor processes span attributes, **span event attributes**, and `exception.message` /
  `exception.stacktrace`.
- Two mechanisms run together: by name (content attributes such as `gen_ai.input.messages`,
  `gen_ai.output.messages`, `gen_ai.tool.call.*` and the Strands event `content` keys), and by pattern
  inside any string value (AWS access key IDs, secret-key-shaped strings, bearer and authorization
  tokens, email addresses, plus user regexes).
- Default policy: content attributes and events are removed. Stack traces are kept with matched
  patterns masked and file paths reduced to their basename.
- If a rule raises, every content attribute and event on that span is dropped, the span itself is kept,
  and `agentic_observability_aws.redaction.failures` is incremented.
- The toolkit never enables any upstream content-capture flag.
- Diagnostics never print values that matched a detector.

## Consequences
Where attribute-name redaction is enough, the docs point users to `AWS_REDACT_SPAN_ATTRIBUTES` first.
The toolkit is needed for events, stack traces and in-value patterns.
