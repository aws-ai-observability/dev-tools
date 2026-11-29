"""V-07: Weaver live-check bridge."""

from __future__ import annotations

from typing import Any

import pytest
from conftest import docker_available, load

from agentic_observability_aws.core.findings import Severity
from agentic_observability_aws.processors.pipeline import Pipeline
from agentic_observability_aws.processors.validator import weaver
from agentic_observability_aws.processors.validator.runner import ValidationOptions, validate


def _advice(id_: str, level: str, **context: Any) -> dict[str, Any]:
    return {
        "type": "PolicyFinding",
        "id": id_,
        "level": level,
        "message": f"{id_} msg",
        "context": context,
    }


# Shape taken from a real v0.28.0 report (`--format json --output http`).
REPORT: dict[str, Any] = {
    "samples": [
        {
            "resource": {
                "attributes": [
                    {
                        "name": "service.name",
                        "value": "fixture-agent",
                        "live_check_result": {
                            "all_advice": [_advice("unexpected_attribute", "improvement")]
                        },
                    }
                ]
            }
        },
        {
            "span": {
                "name": "chat",
                "trace_id": "a" * 32,
                "span_id": "b" * 16,
                "attributes": [
                    {
                        "name": "gen_ai.system",
                        "value": "strands-agents",
                        "live_check_result": {
                            "all_advice": [
                                _advice("deprecated", "violation", attribute_key="gen_ai.system"),
                                _advice("not_stable", "improvement"),
                                _advice(
                                    "undefined_enum_variant",
                                    "information",
                                    attribute_key="gen_ai.system",
                                    attribute_value="strands-agents",
                                ),
                            ]
                        },
                    }
                ],
                "span_events": [
                    {
                        "name": "gen_ai.user.message",
                        "attributes": [
                            {
                                "name": "content",
                                "value": "SECRET PROMPT",
                                "live_check_result": {
                                    "all_advice": [_advice("missing_attribute", "violation")]
                                },
                            }
                        ],
                        "live_check_result": {"all_advice": []},
                    }
                ],
                "live_check_result": {"all_advice": []},
            }
        },
    ],
    "statistics": {},
}


def test_parse_report_maps_levels_locations_and_spans() -> None:
    findings = {(f.code, f.context.get("location")): f for f in weaver.parse_report(REPORT)}
    assert set(findings) == {
        ("unexpected_attribute", "service.name"),
        ("deprecated", "gen_ai.system"),
        ("undefined_enum_variant", "gen_ai.system"),
        ("missing_attribute", "event gen_ai.user.message / content"),
    }
    dep = findings[("deprecated", "gen_ai.system")]
    assert dep.severity is Severity.ERROR and dep.source == "weaver"
    assert (dep.trace_id, dep.span_id, dep.span_name) == ("a" * 32, "b" * 16, "chat")
    assert findings[("unexpected_attribute", "service.name")].span_name == "resource"
    assert findings[("undefined_enum_variant", "gen_ai.system")].severity is Severity.INFO


def test_parse_report_never_copies_values() -> None:
    blob = repr([f.to_dict() for f in weaver.parse_report(REPORT, exclude=())])
    assert "SECRET PROMPT" not in blob
    assert "attribute_value" not in blob


def test_not_stable_is_excluded_by_default() -> None:
    assert "not_stable" not in {f.code for f in weaver.parse_report(REPORT)}
    assert "not_stable" in {f.code for f in weaver.parse_report(REPORT, exclude=())}


def test_registry_and_image_follow_target_yaml() -> None:
    assert weaver.default_registry() == (
        "https://github.com/open-telemetry/semantic-conventions-genai.git@v0.1.0[model]"
    )
    assert weaver.default_image() == "otel/weaver:v0.28.0"


def test_unavailable_without_weaver_or_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(weaver.shutil, "which", lambda _name: None)
    with pytest.raises(weaver.WeaverUnavailable, match="Weaver not found"):
        weaver.run(load("botocore/0.66b2/converse_success.json"))


@pytest.mark.integration
@pytest.mark.skipif(not docker_available(), reason="needs Docker")
def test_live_check_against_genai_v0_1_0() -> None:
    """Raw Strands output trips Weaver's deprecation advisor; normalized output does not."""
    raw = load("strands/1.68.0/default/single_agent_tool.json")
    raw_findings = validate(raw, ValidationOptions(conformance=True))
    deprecated = {
        f.context.get("attribute_key")
        for f in raw_findings
        if f.source == "weaver" and f.code == "deprecated"
    }
    assert {
        "gen_ai.system",
        "gen_ai.usage.prompt_tokens",
        "gen_ai.usage.completion_tokens",
    } <= deprecated

    normalized = Pipeline().process_batch(load("strands/1.68.0/default/single_agent_tool.json"))
    after = [f for f in weaver.run(normalized) if f.code == "deprecated"]
    assert after == []
