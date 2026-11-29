"""Amazon Bedrock: reuse opentelemetry-instrumentation-botocore for inference; add Guardrail and
Knowledge Base telemetry for ApplyGuardrail, Retrieve and RetrieveAndGenerate, and guardrail
metadata on Converse (ADR-0001).

* :mod:`.hooks`: botocore request/response hooks (backlog B-01 to B-03).
* :mod:`.pricing`: versioned price tables and cost estimates (B-04).

Source behaviour: tests/fixtures/botocore/0.66b2.
"""
