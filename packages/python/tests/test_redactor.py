"""V-10: redaction of attributes, events and stack traces; fail-closed behaviour (ADR-0004)."""

from __future__ import annotations

import pytest
from conftest import STRANDS_FIXTURES, by_op, load

from agentic_observability_aws.core.model import Event, Link, Span, Status
from agentic_observability_aws.processors.normalizer.engine import Report
from agentic_observability_aws.processors.redactor import redactor as redactor_mod
from agentic_observability_aws.processors.redactor.detectors import BUILTIN_DETECTORS, find_all
from agentic_observability_aws.processors.redactor.redactor import RedactionPolicy, Redactor
from agentic_observability_aws.processors.validator import content

AWS_KEY = "AKIA" + "IOSFODNN7EXAMPLE"  # AWS documentation example key, split to avoid scanners
AWS_SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCY" + "EXAMPLEKEY"


def span(**attrs: object) -> Span:
    return Span(trace_id="1" * 32, span_id="2" * 16, name="s", attributes=dict(attrs))


@pytest.mark.parametrize("fixture", STRANDS_FIXTURES)
def test_default_policy_leaves_no_content(fixture: str) -> None:
    batch = load(fixture)
    r = Redactor()
    for s in batch.spans():
        r.redact(s)
    leftovers = [f for f in content.run(batch) if f.code.startswith("CONTENT-")]
    assert leftovers == []
    # Exception events are kept, not dropped.
    if "tool_error" in fixture:
        tool = by_op(batch, "execute_tool")[0]
        assert [e.name for e in tool.events] == ["exception"]


def test_stacktrace_paths_are_reduced_to_basenames() -> None:
    batch = load("strands/1.68.0/default/tool_error.json")
    tool = by_op(batch, "execute_tool")[0]
    Redactor().redact(tool)
    trace = tool.events[0].attributes["exception.stacktrace"]
    assert 'File "decorator.py", line 654' in trace
    assert "<site-packages>/" not in trace and "<stdlib>/" not in trace
    assert "RuntimeError: synthetic dependency unavailable" in trace


def test_absolute_paths_in_stacktraces() -> None:
    s = span()
    s.events = [
        Event(
            "exception",
            1,
            {"exception.stacktrace": 'File "/home/alice/app/agent.py", line 3\n  at /opt/x/y/z.js'},
        )
    ]
    Redactor().redact(s)
    trace = s.events[0].attributes["exception.stacktrace"]
    assert "/home/alice" not in trace and "/opt/x" not in trace
    assert 'File "agent.py"' in trace


@pytest.mark.parametrize(
    ("text", "detector"),
    [
        (f"key={AWS_KEY}", "aws_access_key_id"),
        (f"secret {AWS_SECRET} end", "aws_secret_access_key"),
        ("Authorization: Bearer abcdefghijklmnop.qrstuv", "bearer_token"),
        ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N", "jwt"),
        ("contact jane.doe@example.com today", "email"),
        ('{"api_key": "sk-live-1234567890"}', "authorization_value"),
        ("password=hunter2hunter2", "authorization_value"),
        ("-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----", "private_key"),
    ],
)
def test_detectors_mask_in_value_patterns(text: str, detector: str) -> None:
    s = span(**{"app.note": text})
    report = Report()
    Redactor().redact(s, report)
    assert f"[REDACTED:{detector}]" in s.attributes["app.note"]
    assert report.changes[0].detail[f"masked.{detector}"] >= 1


@pytest.mark.parametrize(
    "text",
    [
        "da39a3ee5e6b4b0d3255bfef95601890afd80709",  # sha1 hex: lowercase, no mixed case
        "8a5f52c2-6394-47c0-83d7-604ce0fc4ef5",  # uuid
        "anthropic.claude-sonnet-4-v1:0",
        "tooluse_0001",
        "user@localhost",
    ],
)
def test_detectors_ignore_common_identifiers(text: str) -> None:
    assert find_all(text, tuple(BUILTIN_DETECTORS.values())) == []


def test_patterns_apply_inside_lists_events_status_and_links() -> None:
    from agentic_observability_aws.core.model import Link

    s = span(**{"app.list": ["ok", f"x {AWS_KEY}"]})
    s.events = [Event("custom", 1, {"note": f"k {AWS_KEY}"})]
    s.status = Status("STATUS_CODE_ERROR", f"failed with {AWS_KEY}")
    s.links = [Link("3" * 32, "4" * 16, attributes={"l": AWS_KEY})]
    Redactor().redact(s)
    blob = repr((s.attributes, s.events, s.status, s.links))
    assert AWS_KEY not in blob


def test_mask_mode_keeps_structure() -> None:
    batch = load("strands/1.68.0/gen_ai_latest_experimental/single_agent_tool.json")
    tool = by_op(batch, "execute_tool")[0]
    Redactor(RedactionPolicy(content="mask")).redact(tool)
    assert tool.attributes["gen_ai.tool.call.arguments"] == "[REDACTED]"
    assert tool.events and all(
        v == "[REDACTED]" for e in tool.events for v in e.attributes.values()
    )


def test_keep_mode_still_masks_patterns() -> None:
    s = span(**{"gen_ai.input.messages": f"my key is {AWS_KEY}"})
    Redactor(RedactionPolicy(content="keep")).redact(s)
    assert s.attributes["gen_ai.input.messages"] == "my key is [REDACTED:aws_access_key_id]"


def test_custom_patterns() -> None:
    s = span(**{"app.order": "order ORD-12345 shipped"})
    Redactor(RedactionPolicy(custom_patterns={"order_id": r"ORD-\d+"})).redact(s)
    assert s.attributes["app.order"] == "order [REDACTED:order_id] shipped"


def test_unknown_detector_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown detectors"):
        Redactor(RedactionPolicy(detectors=("nope",)))


def test_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: object, **__: object) -> None:
        raise RuntimeError("detector bug")

    monkeypatch.setattr(redactor_mod, "mask", boom)
    batch = load("strands/1.68.0/gen_ai_latest_experimental/tool_error.json")
    tool = by_op(batch, "execute_tool")[0]
    r = Redactor()
    report = Report()
    tool.links = [
        Link(trace_id="1" * 32, span_id="3" * 16, attributes={"custom": "private link payload"})
    ]
    tool.status.message = "private status payload"
    tool.attributes["custom"] = "private attribute payload"
    r.redact(tool, report)
    assert tool.events == []  # every event dropped, including the stack trace
    assert "gen_ai.tool.call.arguments" not in tool.attributes
    assert tool.attributes == {}
    assert tool.status.message == ""
    assert all(link.attributes == {} for link in tool.links)
    assert r.failures == 1
    assert report.changes[0].detail == {"failures": 1}
