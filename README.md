# agentic-observability-aws

> Release line 0.0.x: research, architecture, fixtures and scaffold are complete. v0.1 is the current milestone ([ROADMAP](ROADMAP.md)).

An open-source, AWS-first, OpenTelemetry-native toolkit for the telemetry of production AI and
agentic AI systems built on Amazon Bedrock, Amazon Bedrock AgentCore and the Strands Agents SDK,
and viewed in Amazon CloudWatch / CloudWatch Omni or any OTLP backend.

It **extends** the telemetry those services and frameworks already emit. It does not replace them:

- **Reconcile** Strands and botocore/Bedrock telemetry to OpenTelemetry
  [semantic-conventions-genai v0.1.0](specifications/semantic-conventions/README.md): deprecated names,
  framework-as-provider, double-counted token usage.
- **Validate** across spans, which per-span schema checkers can't do: root `session.id` for CloudWatch Omni
  sessions, parent integrity, AWS OTLP endpoint limits, content exposure. Per-span conformance is delegated
  to [OTel Weaver](https://github.com/open-telemetry/weaver).
- **Redact** prompts, completions, tool arguments and secrets in attributes, span events and stack traces,
  failing closed.
- **Fill Bedrock gaps**: GenAI telemetry for ApplyGuardrail, Retrieve and RetrieveAndGenerate.
- **Agent reliability**: behavioural rules, chaos-experiment analysis, and agent-outcome SLIs that feed
  CloudWatch Application Signals SLOs.

It is deliberately **not** a backend, dashboard, agent framework or chaos platform.

