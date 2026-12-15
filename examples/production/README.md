# Private ECS Collector reference

This task template is API-shape validated offline against botocore. It has not been deployed in
an AWS account. Provisioning, backend permissions and a workload smoke test remain environment
responsibilities. It uses the generated CloudWatch config embedded in the image.

Replace `REPLACE_ACCOUNT_ID`, `REPLACE_REGION` and `REPLACE_IMAGE_DIGEST` in
[`ecs-task-definition.json`](ecs-task-definition.json). Use the amd64 release image digest or
mirror that digest into private ECR. Review the rendered JSON before registering it. The template
uses the Fargate-supported 512 CPU / 1024 MiB combination, Linux X86_64, `awsvpc`, a nonroot user,
read-only root filesystem, dropped capabilities and a 60-second stop timeout.
These settings follow [AWS task definition parameters](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task_definition_parameters.html).

Prepare two distinct roles: the **task role** grants only telemetry writes to the intended
CloudWatch destination; the **execution role** grants log stream writes to the pre-created
`/ecs/aoa-collector` group (and ECR pull permissions if using a private mirror). Set retention
and encryption on both that operational log group and `/ai/agents`. Consult
[CloudWatch OTLP setup](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-OTLPSimplesetup.html)
for current destination prerequisites and policies. Task code must not receive execution-role
credentials. Do not inject access keys into the template.

Run it in private subnets with no public IP, restrict ingress to the workload security group on
4318, and allow only required registry, logs and telemetry egress. Reference OTLP receivers are
plaintext: use loopback within an application task or terminate authenticated TLS in a trusted
proxy for traffic crossing task/host boundaries. Although only 4318 is mapped here, the default
config also listens on 4317; deny access to it in the security group. The image has no shell/curl
for an ECS command health check. Use an external OTLP probe and verify backend receipt; process
liveness alone does not prove delivery.

For a standalone service, keep at least two tasks across availability zones and configure service
rollback alarms. The default has no tail sampling; independent replicas are safe for stateless
normalization. Tail sampling additionally requires routing every span of a trace to the same
Collector instance, bounded decision windows and drain-aware rollout. Read the
[production guide](../../docs/production.md) before enabling it.

After replacing placeholders, register the reviewed task definition with your normal deployment
pipeline, then canary with synthetic traces. Registration alone starts no service. AWS execution
is intentionally excluded from this example and its tests. Record the prior task revision and
image digest so rollback is immediate. CloudWatch logs are passed through; send sensitive logs
only after adding a separately validated log redaction policy.
