# Collector image (v1.0 milestone). Build the binary first:
#   ocb --config builder-config.yaml   ->   _build/agentic-observability-aws-collector
# Building and pushing images to a registry requires explicit approval.
FROM gcr.io/distroless/static-debian12:nonroot
COPY _build/agentic-observability-aws-collector /otelcol
COPY config/cloudwatch-otlp.yaml /etc/otelcol/config.yaml
EXPOSE 4317 4318
ENTRYPOINT ["/otelcol", "--config=/etc/otelcol/config.yaml"]
