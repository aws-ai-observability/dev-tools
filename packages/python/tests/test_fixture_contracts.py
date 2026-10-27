"""Contract tests: pin the upstream telemetry behaviour that the toolkit's design relies on.

If an upstream release changes any of these facts, the failing test identifies which
mapping or validation rule needs revisiting. Fixtures: tests/fixtures/ at the repo root.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures"
STRANDS = FIXTURES / "strands" / "1.68.0"
BOTOCORE = FIXTURES / "botocore" / "0.66b2"
MODES = ["default", "gen_ai_latest_experimental"]
LATEST_SINGLE = STRANDS / "gen_ai_latest_experimental" / "single_agent_tool.json"

Span = dict[str, Any]


def _value(v: dict[str, Any]) -> Any:
    for key in ("stringValue", "boolValue", "doubleValue"):
        if key in v:
            return v[key]
    if "intValue" in v:
        return int(v["intValue"])
    return v


def spans(path: Path) -> list[Span]:
    data = json.loads(path.read_text())
    out: list[Span] = []
    for rs in data["resourceSpans"]:
        for ss in rs["scopeSpans"]:
            for sp in ss["spans"]:
                sp["attrs"] = {a["key"]: _value(a["value"]) for a in sp.get("attributes", [])}
                out.append(sp)
    return out


def by_op(sps: list[Span], op: str) -> Iterator[Span]:
    return (s for s in sps if s["attrs"].get("gen_ai.operation.name") == op)


def roots(sps: list[Span]) -> list[Span]:
    ids = {s["spanId"] for s in sps}
    return [s for s in sps if s.get("parentSpanId") not in ids]


# --- Strands 1.68.0 -------------------------------------------------------------------------


@pytest.mark.parametrize("mode", MODES)
def test_strands_agent_span_repeats_child_model_usage(mode: str) -> None:
    """Agent span carries the sum of chat-span usage, so summing all spans double-counts."""
    sps = spans(STRANDS / mode / "single_agent_tool.json")
    agent = next(by_op(sps, "invoke_agent"))
    chat_total = sum(s["attrs"]["gen_ai.usage.input_tokens"] for s in by_op(sps, "chat"))
    assert agent["attrs"]["gen_ai.usage.input_tokens"] == chat_total == 470


@pytest.mark.parametrize("mode", MODES)
def test_strands_still_emits_deprecated_prompt_completion_tokens(mode: str) -> None:
    chat = next(by_op(spans(STRANDS / mode / "single_agent_tool.json"), "chat"))
    assert "gen_ai.usage.prompt_tokens" in chat["attrs"]
    assert "gen_ai.usage.completion_tokens" in chat["attrs"]


def test_strands_provider_attribute_by_mode() -> None:
    default = next(by_op(spans(STRANDS / "default" / "single_agent_tool.json"), "chat"))
    latest = next(by_op(spans(LATEST_SINGLE), "chat"))
    assert default["attrs"]["gen_ai.system"] == "strands-agents"
    assert "gen_ai.provider.name" not in default["attrs"]
    # Latest mode names the framework, not the model provider, as the provider.
    assert latest["attrs"]["gen_ai.provider.name"] == "strands-agents"
    assert "gen_ai.system" not in latest["attrs"]


def test_strands_latest_uses_pre_v0_1_0_cache_write_name() -> None:
    agent = next(by_op(spans(LATEST_SINGLE), "invoke_agent"))
    assert "gen_ai.usage.cache_creation.input_tokens" in agent["attrs"]
    assert "gen_ai.usage.cache_write.input_tokens" not in agent["attrs"]


@pytest.mark.parametrize("mode", MODES)
def test_strands_all_agent_spans_are_internal(mode: str) -> None:
    for s in spans(STRANDS / mode / "single_agent_tool.json"):
        assert s["kind"] == "SPAN_KIND_INTERNAL"


@pytest.mark.parametrize("mode", MODES)
def test_strands_captures_message_content_by_default(mode: str) -> None:
    """No content opt-in was set, yet message content is recorded."""
    sps = spans(STRANDS / mode / "single_agent_tool.json")
    event_keys = {
        a["key"] for s in sps for e in s.get("events", []) for a in e.get("attributes", [])
    }
    assert event_keys & {"content", "gen_ai.input.messages", "gen_ai.output.messages"}


def test_strands_latest_puts_tool_arguments_and_results_in_span_attributes() -> None:
    tool = next(by_op(spans(LATEST_SINGLE), "execute_tool"))
    assert "gen_ai.tool.call.arguments" in tool["attrs"]
    assert "gen_ai.tool.call.result" in tool["attrs"]


@pytest.mark.parametrize("mode", MODES)
def test_strands_tool_error_records_stacktrace(mode: str) -> None:
    tool = next(by_op(spans(STRANDS / mode / "tool_error.json"), "execute_tool"))
    assert tool["status"]["code"] == "STATUS_CODE_ERROR"
    assert tool["attrs"]["gen_ai.tool.status"] == "error"
    exc = next(e for e in tool["events"] if e["name"] == "exception")
    assert "exception.stacktrace" in {a["key"] for a in exc["attributes"]}


@pytest.mark.parametrize("mode", MODES)
def test_strands_graph_root_has_no_session_id(mode: str) -> None:
    """Omni groups sessions by session.id on the root span; graphs lose it."""
    sps = spans(STRANDS / mode / "multi_agent_graph.json")
    (root,) = roots(sps)
    assert root["name"] == "invoke_graph"
    assert root["kind"] == "SPAN_KIND_CLIENT"
    assert "session.id" not in root["attrs"]
    assert all("session.id" in s["attrs"] for s in by_op(sps, "invoke_agent"))


@pytest.mark.parametrize("mode", MODES)
def test_strands_loop_fixture_repeats_identical_tool_calls(mode: str) -> None:
    tools = list(by_op(spans(STRANDS / mode / "tool_loop.json"), "execute_tool"))
    assert len(tools) == 5
    assert {t["attrs"]["gen_ai.tool.name"] for t in tools} == {"lookup_order_status"}


# --- opentelemetry-instrumentation-botocore 0.66b2 -------------------------------------------


def test_botocore_converse_uses_deprecated_gen_ai_system() -> None:
    (s,) = spans(BOTOCORE / "converse_success.json")
    assert s["name"] == "chat anthropic.claude-fixture-v1"
    assert s["kind"] == "SPAN_KIND_CLIENT"
    assert s["attrs"]["gen_ai.system"] == "aws.bedrock"
    assert "gen_ai.provider.name" not in s["attrs"]
    assert s["attrs"]["gen_ai.usage.input_tokens"] == 42


def test_botocore_throttling_sets_error_type() -> None:
    (s,) = spans(BOTOCORE / "converse_throttled.json")
    assert s["status"]["code"] == "STATUS_CODE_ERROR"
    assert s["attrs"]["error.type"] == "ThrottlingException"
    assert s["attrs"]["http.status_code"] == 429


@pytest.mark.parametrize(
    "fixture",
    ["apply_guardrail.json", "retrieve.json", "retrieve_and_generate.json"],
)
def test_botocore_has_no_genai_attributes_for_guardrail_and_retrieval(fixture: str) -> None:
    (s,) = spans(BOTOCORE / fixture)
    assert s["attrs"]["rpc.system"] == "aws-api"
    assert not [k for k in s["attrs"] if k.startswith("gen_ai.")]
