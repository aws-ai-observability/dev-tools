"""V-02: mapping-file schema and loader."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import FIXTURES, REPO

from agentic_observability_aws.core.specs import available_mappings, mapping_path
from agentic_observability_aws.processors.normalizer.mapping import (
    MappingError,
    load_mapping,
    mapping_json_schema,
    parse_mapping,
)

SCHEMA = REPO / "specifications" / "telemetry-schemas" / "attribute-mapping.schema.json"
CONTRACTS = Path(__file__).parent / "test_fixture_contracts.py"


def _shipped() -> dict[str, Any]:
    data = yaml.safe_load(mapping_path("otel-genai@0.1.0").read_text())
    assert isinstance(data, dict)
    return data


def test_shipped_mapping_loads() -> None:
    m = load_mapping("otel-genai@0.1.0")
    assert m.target == "otel-genai@0.1.0"
    assert {r.action for r in m.rules} == {"rename", "remove", "provider_fixup", "usage_rollup"}
    assert "otel-genai@0.1.0" in available_mappings()


def test_committed_json_schema_matches_models() -> None:
    expected = json.dumps(mapping_json_schema(), indent=2, sort_keys=True) + "\n"
    assert SCHEMA.read_text() == expected, (
        "regenerate specifications/telemetry-schemas/attribute-mapping.schema.json "
        "from mapping_json_schema()"
    )


def test_every_rule_cites_existing_evidence() -> None:
    contract_source = CONTRACTS.read_text()
    for rule in load_mapping("otel-genai@0.1.0").rules:
        for fixture in rule.evidence.fixtures:
            assert (FIXTURES / fixture).is_file(), f"{rule.id}: missing fixture {fixture}"
        for test in rule.evidence.tests:
            assert f"def {test}(" in contract_source, f"{rule.id}: missing contract test {test}"


def _with(mutate: Any) -> dict[str, Any]:
    data = _shipped()
    mutate(data)
    return data


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d["rules"].append(dict(d["rules"][0])), "duplicate rule ids"),
        (lambda d: d["rules"][0].update(applies_to=["unknown-source@1.0"]), "undeclared sources"),
        (lambda d: d["rules"][0].update(evidence={}), "evidence must cite"),
        (lambda d: d["rules"][0].update(action="explode"), "action"),
        (lambda d: d["rules"][0].update(surprise=1), "surprise"),
        (lambda d: d.update(schema_version=2), "schema_version"),
        (
            lambda d: d["rules"][1]["derive"][1].update(matches="("),
            "regular expression|unterminated|missing",
        ),
    ],
)
def test_invalid_mapping_files_are_rejected(mutate: Any, message: str) -> None:
    with pytest.raises(MappingError, match=message):
        parse_mapping(_with(mutate))


def test_missing_mapping_file() -> None:
    with pytest.raises(MappingError, match="not found"):
        load_mapping("otel-genai@9.9.9")
