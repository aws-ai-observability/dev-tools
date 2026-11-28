"""Capture Strands Agents spans with a scripted model (no network, no AWS).

Usage: python capture_strands.py <scenario> <out.json>
The OTEL_SEMCONV_STABILITY_OPT_IN env var selects the convention mode.
"""

from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

exporter = InMemorySpanExporter()
provider = TracerProvider(resource=Resource.create({"service.name": "fixture-agent"}))
provider.add_span_processor(SimpleSpanProcessor(exporter))
trace.set_tracer_provider(provider)

from otlp_json import to_otlp_json  # noqa: E402
from strands import Agent, tool  # noqa: E402
from strands.models.model import Model  # noqa: E402


def _text_turn(text: str, inp: int, out: int) -> list[dict[str, Any]]:
    return [
        {"messageStart": {"role": "assistant"}},
        {"contentBlockStart": {"start": {}}},
        {"contentBlockDelta": {"delta": {"text": text}}},
        {"contentBlockStop": {}},
        {"messageStop": {"stopReason": "end_turn"}},
        {"metadata": {"usage": {"inputTokens": inp, "outputTokens": out, "totalTokens": inp + out},
                      "metrics": {"latencyMs": 120}}},
    ]


def _tool_turn(name: str, tool_use_id: str, args_json: str, inp: int, out: int) -> list[dict[str, Any]]:
    return [
        {"messageStart": {"role": "assistant"}},
        {"contentBlockStart": {"start": {"toolUse": {"name": name, "toolUseId": tool_use_id}}}},
        {"contentBlockDelta": {"delta": {"toolUse": {"input": args_json}}}},
        {"contentBlockStop": {}},
        {"messageStop": {"stopReason": "tool_use"}},
        {"metadata": {"usage": {"inputTokens": inp, "outputTokens": out, "totalTokens": inp + out},
                      "metrics": {"latencyMs": 95}}},
    ]


class ScriptedModel(Model):
    """Replays a fixed list of Converse-style stream turns."""

    def __init__(self, turns: list[list[dict[str, Any]]], model_id: str = "scripted.fixture-model-v1"):
        self._turns = list(turns)
        self.config = {"model_id": model_id}

    def update_config(self, **model_config: Any) -> None:
        self.config.update(model_config)

    def get_config(self) -> Any:
        return self.config

    async def structured_output(self, *args: Any, **kwargs: Any):  # pragma: no cover
        raise NotImplementedError

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs) -> AsyncIterator[Any]:
        for event in self._turns.pop(0):
            yield event


@tool
def lookup_order_status(order_id: str) -> str:
    """Return the shipping status for a synthetic order ID."""
    return f"order {order_id}: shipped"


@tool
def failing_inventory_check(sku: str) -> str:
    """Synthetic tool that always fails."""
    raise RuntimeError("synthetic dependency unavailable")


ATTRS = {"session.id": "synthetic-session-0001"}


def single_agent_tool() -> None:
    model = ScriptedModel([
        _tool_turn("lookup_order_status", "tooluse_0001", '{"order_id": "A-100"}', 210, 18),
        _text_turn("Order A-100 has shipped.", 260, 9),
    ])
    agent = Agent(name="support_agent", model=model, tools=[lookup_order_status],
                  system_prompt="You are a synthetic fixture agent.", trace_attributes=ATTRS,
                  callback_handler=None)
    agent("Where is order A-100?")


def tool_error() -> None:
    model = ScriptedModel([
        _tool_turn("failing_inventory_check", "tooluse_0002", '{"sku": "SKU-1"}', 200, 15),
        _text_turn("The inventory service is unavailable.", 240, 8),
    ])
    agent = Agent(name="inventory_agent", model=model, tools=[failing_inventory_check],
                  trace_attributes=ATTRS, callback_handler=None)
    agent("Is SKU-1 in stock?")


def tool_loop() -> None:
    """Same tool called repeatedly with identical args: loop-detection fixture."""
    turns = [_tool_turn("lookup_order_status", f"tooluse_1{i:03d}", '{"order_id": "A-100"}', 200 + 30 * i, 18)
             for i in range(5)]
    turns.append(_text_turn("Order A-100 has shipped.", 400, 9))
    agent = Agent(name="looping_agent", model=ScriptedModel(turns), tools=[lookup_order_status],
                  trace_attributes=ATTRS, callback_handler=None)
    agent("Where is order A-100?")


def multi_agent_graph() -> None:
    from strands.multiagent import GraphBuilder

    research = Agent(name="research_agent", model=ScriptedModel([_text_turn("Findings: synthetic.", 120, 6)]),
                     trace_attributes=ATTRS, callback_handler=None)
    writer = Agent(name="writer_agent", model=ScriptedModel([_text_turn("Summary: synthetic.", 150, 5)]),
                   trace_attributes=ATTRS, callback_handler=None)
    b = GraphBuilder()
    b.add_node(research, "research")
    b.add_node(writer, "writer")
    b.add_edge("research", "writer")
    b.set_entry_point("research")
    graph = b.build()
    graph("Summarise synthetic topic X.")


SCENARIOS = {f.__name__: f for f in (single_agent_tool, tool_error, tool_loop, multi_agent_graph)}

if __name__ == "__main__":
    name, out = sys.argv[1], sys.argv[2]
    SCENARIOS[name]()
    provider.force_flush()
    spans = exporter.get_finished_spans()
    with open(out, "w") as fh:
        fh.write(to_otlp_json(spans))
    print(f"{name}: {len(spans)} spans -> {out}")
