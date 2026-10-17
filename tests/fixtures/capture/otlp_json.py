"""Encode finished SDK spans as OTLP/JSON (hex IDs, per the OTLP JSON spec)."""

from __future__ import annotations

import base64
import json

from google.protobuf.json_format import MessageToDict
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans


def _hexify(obj):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in ("traceId", "spanId", "parentSpanId") and isinstance(v, str) and v:
                out[k] = base64.b64decode(v).hex()
            else:
                out[k] = _hexify(v)
        return out
    if isinstance(obj, list):
        return [_hexify(v) for v in obj]
    return obj


def to_otlp_json(spans) -> str:
    req = encode_spans(spans)
    d = MessageToDict(req, preserving_proto_field_name=False)
    return json.dumps(_hexify(d), indent=2, sort_keys=True) + "\n"
