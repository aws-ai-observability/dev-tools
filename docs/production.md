# Production deployment and operations

Version 1.0 stabilizes the toolkit APIs and ships a tested Collector distribution. It does not
certify an arbitrary workload or provision an AWS account. Use the [API/migration contract](api-stability.md),
[security policy](../SECURITY.md), and measured [benchmarks](../benchmarks/README.md) in your rollout review.

## Choose a telemetry path

### SDK directly to CloudWatch

```mermaid
flowchart LR
  App[Existing ADOT or OTel provider] --> Batch[BatchSpanProcessor]
  Batch --> Wrapper[ReconcilingSpanExporter]
  Wrapper --> CW[CloudWatch OTLP]
```

Use the [Python CloudWatch example](../examples/cloudwatch/README.md) when no intermediary is
needed. Wrap every intended exporter before the first request. Workload credentials sign the
OTLP request; SDK and exporter shutdown belong to the application lifecycle. Inspect
`ConfigureResult.not_wrapped` and treat unexpected entries as a failed startup check. Explicit
exporter wrapping avoids dependence on private provider layouts. A second independently
registered exporter can bypass redaction; inspect all destinations.

In AgentCore, keep the installed ADOT provider and propagation. Attach the Python toolkit after
initialization; use `doctor agentcore` and fixture-backed validation before canarying. Do not
install a competing provider. Identity, IAM, Region and live service readiness require validation
in the target account. No live-account validation is claimed by this release.

### SDK and a private Collector gateway

```mermaid
flowchart LR
  Py[Python provider and redacting wrapper] --> OTLP[Private OTLP transport]
  JS[Node provider and redacting wrapper] --> OTLP
  OTLP --> Col[Collector replicas]
  Col --> CloudWatch
  Col --> Other[Other OTLP backends]
```

Use SDK redaction for pattern detection and cross-span enrichment; use generated Collector
configs for centralized name-based content removal and backend routing. The same trace may be
routed to multiple backends; budget queue memory and egress per exporter. Isolate tenants with
separate tasks, credentials, receivers and destination scopes. The toolkit is not a tenant
identity or authorization service.

The [ECS Fargate reference](../examples/production/README.md) separates task and execution roles
and pins a nonroot image. A sidecar can use loopback and avoid a network ingress surface. A
shared gateway needs private networking and authenticated TLS for traffic crossing trust
boundaries. The generated `0.0.0.0` receivers are container listeners, not a public service
configuration. Never expose them directly to the internet. The Collector build/runtime follows
[upstream OCB guidance](https://opentelemetry.io/docs/collector/extend/ocb/); review
[OTel configuration security guidance](https://opentelemetry.io/docs/security/config-best-practices/)
when adding receivers or extensions.

### Complete-execution analysis and SLO metrics

```mermaid
flowchart LR
  Assembler[Caller assembles complete unsampled executions] --> Analysis[Behavior and chaos analysis]
  Assembler --> SLI[Explicit outcome SLI counters]
  SLI --> Meter[Application-owned OTel Meter and metrics exporter]
  Meter --> Signals[CloudWatch and Application Signals SLOs]
```

Span export batches are not complete traces. The caller must assemble complete executions,
exclude duplicate delivery and supply explicit outcomes before invoking the reliability APIs.
Unknown outcomes count bad; insufficient evidence fails the offline gate. Do not compute SLO
compliance from a tail-sampled denominator. The traces Collector configs do not install a metrics
export pipeline for the SDK's SLI counters. Configure your metrics pipeline independently and
validate its dimensions and delivery. Application Signals owns rolling compliance and burn rates.

## Capacity and failure behavior

The SDK defaults to at most 10,000 active reconciliation trace states, evicting the least recently
used when full. Eviction and late children weaken cross-span reconciliation; they do not bypass
redaction. This is a trace-count bound, not a total memory guarantee. Bound maximum execution
size, attributes, event counts and input depth at the source. Offline loaders read whole files;
use size-limited isolated workers for externally supplied data.

Prefer BatchSpanProcessor in production. Its finite queue can drop spans during overload or
backend outages. Configure queue size, export timeout, batch size and shutdown timeout for your
request rate. Python processes the wrapper on the batch worker thread; Node runs synchronous
transformation on its event loop when the exporter is called. Neither SDK promises zero impact
on application latency. No queue here guarantees crash durability or exactly-once export.

Collector `memory_limiter` precedes transformations and batching. Run with a container memory
limit greater than the configured limiter, then load-test headroom for exporter queues and
optional tail-sampling state. Tail sampling additionally requires every span of a trace to
reach the same instance and a decision wait long enough for the workload; see the
[behavioral guide](behavior.md#tail-sampling). Do not put round-robin balancing in front of
independent sampling replicas. In-memory queues and pending sampling decisions are lost on
crash/replacement. Plan drain time and acceptable loss explicitly.

Normalization/enrichment failures preserve application execution and still attempt redaction.
A detector failure clears all span attributes, events, link attributes and status text. Exporter
processing failures drop the batch; Collector privacy processor errors propagate and drop affected
data. These failures reduce visibility, so alert on them. Raw replay, `keep` and disabled
redaction are explicit opt-outs; prohibit them in the deployment pipeline for sensitive workloads.
Resource/scope metadata, names, attribute keys, baggage, binary data and arbitrary logs require
content-free source instrumentation or a separate tested policy.

## Rollout, verification and rollback

1. Pin SDK versions, mapping/schema versions, Collector image digest and generated config. Keep
   the previous package lockfiles, task revision and config available for rollback. No runtime
   mapping or price-table refresh occurs automatically.
2. Validate reference configs with the exact image (`validate --config=...`). Run both SDK suites,
   API guards, golden checks, dependency audits, container integration tests and package smoke
   checks. The ECS template has offline API validation; validate identity and routing separately
   in the destination account before deployment.
3. Canary synthetic spans with no real content. Confirm parentage/session grouping, reconciliation,
   absence of content at **every** destination, and backend receipt. Exercise temporary backend
   unavailability, credential rotation and graceful termination under representative load.
4. Monitor application p95/p99 and event-loop delay, CPU/RSS, processor queue occupancy/drops,
   Collector refused/failed exports and backend accepted counts. Compare sent/accepted counts and
   probe delivery; process uptime alone cannot detect a disconnected exporter. SDK pipeline exposes
   `normalize_failures`/`normalizeFailures`, `enrich_failures`/`enrichFailures`, redactor `failures`
   and exporter `batch_failures`/`batchFailures`; Python also emits the redaction failure counter.
   Integrate these with your existing health/metrics system and alert on sustained increases.
5. Roll out gradually while comparing the same traffic cohort against baseline. Export-path
   microbenchmarks are not an application latency SLO. Set workload-specific acceptance and
   telemetry-loss thresholds before promotion.
6. On privacy failure, stop the affected export destination and investigate with synthetic data.
   On latency, memory or delivery regression, restore the previous tested SDK lockfiles and
   Collector image/config together, drain and restart providers, then repeat the canary. Disabling
   redaction is not a recovery procedure. Already-exported data follows the backend's incident,
   retention and deletion process.

Keep credentials in workload identity or your secret store, never in configs, fixtures, images or
release artifacts. Give runtime roles only destination writes and provision destination groups,
retention, encryption and SLO definitions through your normal infrastructure pipeline. CloudWatch
usage and each additional backend incur their own costs; sampling and size limits need workload
measurement. Reference examples do not create those resources.
