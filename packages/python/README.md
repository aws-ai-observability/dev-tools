# agentic-observability-aws

AWS-first, OpenTelemetry-native toolkit for agentic AI telemetry built on Amazon Bedrock, Amazon
Bedrock AgentCore and the Strands Agents SDK, viewed in Amazon CloudWatch / CloudWatch Omni or any
OTLP backend.

It reconciles Strands and Bedrock spans to OpenTelemetry semantic-conventions-genai v0.1.0, validates
telemetry across spans, redacts sensitive content before export, and adds agent reliability signals.

```bash
pip install agentic-observability-aws
agentic-observability-aws --version
```

Release line 0.0.x reserves the package name. v0.1 delivers the first commands. License: MIT.
