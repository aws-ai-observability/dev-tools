# Examples

Fixture-based examples first. Examples that need AWS will say so at the top and list the costs they incur.

| Example | Needs | Shows |
|---|---|---|
| [`reliability`](reliability/README.md) | Local synthetic fixtures | Outcome SLI counters, CI reliability gates and generated Application Signals SLO requests |
| [`chaos`](chaos/README.md) | Local synthetic fixtures | Baseline/fault degradation, explicit experiment metadata and sampled recovery |
| [`collector-routing`](collector-routing/README.md) | Docker | One Collector fanning out to Tempo and Jaeger; configs for CloudWatch, Langfuse and Datadog |
| [`cloudwatch`](cloudwatch/README.md) | AWS (span ingestion charges) | In-process export to the CloudWatch OTLP endpoint with SigV4 or an API key; the CloudWatch Collector config |

- `behavior.py`: completed-trace rules on the captured loop fixture; no network or AWS.
