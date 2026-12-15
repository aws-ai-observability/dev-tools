# Build from the repository root: docker build -f collector/Dockerfile -t aoa-collector:local .
# Digests pin the multi-platform base manifests; refresh deliberately with security review.
FROM golang:1.26@sha256:5f240956f965ebed294243ca174e775f8357e25d3a7bce8923d69c0909b08f7f AS build
ENV CGO_ENABLED=0 GOMAXPROCS=2 GOFLAGS=-p=2
WORKDIR /src
RUN go install go.opentelemetry.io/collector/cmd/builder@v0.166.0
COPY collector/builder-config.yaml ./builder-config.yaml
RUN builder --config builder-config.yaml

FROM gcr.io/distroless/static-debian12:nonroot@sha256:afa5c872c891853ca7fcf1f12c3edb23f7eeef36189728842dd51042ff57f7ab
LABEL org.opencontainers.image.source="https://github.com/aws-ai-observability/dev-tools" \
      org.opencontainers.image.title="agentic-observability-aws-collector" \
      org.opencontainers.image.licenses="MIT"
COPY --from=build --chown=65532:65532 /src/_build/agentic-observability-aws-collector /otelcol
COPY --chown=65532:65532 collector/config/cloudwatch-otlp.yaml /etc/otelcol/config.yaml
USER 65532:65532
EXPOSE 4317 4318
ENTRYPOINT ["/otelcol"]
CMD ["--config=/etc/otelcol/config.yaml"]
