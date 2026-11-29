"""Mapping-file model and loader (backlog V-02, ADR-0003).

The JSON Schema published at ``specifications/telemetry-schemas/attribute-mapping.schema.json``
is generated from these models (``mapping_json_schema()``); a test keeps the two in sync.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from agentic_observability_aws.core.specs import DEFAULT_MAPPING, mapping_path

ATTRIBUTE_NAME = r"^[a-z0-9_][a-z0-9_.\-]*$"
SOURCE_REF = r"^[a-z0-9][a-z0-9_.\-]*@[0-9A-Za-z.\-+]+(/[a-z0-9_]+)?$"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, frozen=True)


class Evidence(_Model):
    fixtures: list[str] = Field(default_factory=list)
    tests: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _not_empty(self) -> Evidence:
        if not self.fixtures and not self.tests:
            raise ValueError("evidence must cite at least one fixture or contract test")
        return self


class Condition(_Model):
    attribute: Annotated[str, Field(pattern=ATTRIBUTE_NAME)]
    equals: str | int | bool


class SourceSpec(_Model):
    scope_name_prefixes: Annotated[list[str], Field(min_length=1)]


class _Rule(_Model):
    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9\-]*$")]
    description: str | None = None
    applies_to: Annotated[list[Annotated[str, Field(pattern=SOURCE_REF)]], Field(min_length=1)]
    evidence: Evidence

    @property
    def source_names(self) -> frozenset[str]:
        return frozenset(a.split("@", 1)[0] for a in self.applies_to)

    def verified_version(self, source: str) -> str | None:
        for a in self.applies_to:
            name, _, rest = a.partition("@")
            if name == source:
                return rest.split("/", 1)[0]
        return None


class RenameRule(_Rule):
    action: Literal["rename"]
    from_: Annotated[str, Field(alias="from", pattern=ATTRIBUTE_NAME)]
    to: Annotated[str, Field(pattern=ATTRIBUTE_NAME)]
    on_conflict: Literal["keep_target", "keep_source"] = "keep_target"


class RemoveRule(_Rule):
    action: Literal["remove"]
    attributes: Annotated[list[Annotated[str, Field(pattern=ATTRIBUTE_NAME)]], Field(min_length=1)]


class ChildProviderDerivation(_Model):
    from_: Annotated[Literal["child_provider"], Field(alias="from")]


class RequestModelDerivation(_Model):
    from_: Annotated[Literal["request_model"], Field(alias="from")]
    matches: str
    provider: str

    @field_validator("matches")
    @classmethod
    def _compiles(cls, v: str) -> str:
        try:
            re.compile(v)
        except re.error as e:  # not a ValueError, so pydantic would not report it
            raise ValueError(f"invalid regular expression: {e}") from e
        return v


Derivation = Annotated[
    ChildProviderDerivation | RequestModelDerivation, Field(discriminator="from_")
]


class ProviderFixupRule(_Rule):
    action: Literal["provider_fixup"]
    when: Condition
    model_operations: list[str] = Field(default_factory=lambda: ["chat"])
    derive: list[Derivation] = Field(default_factory=list)


class UsageRollupRule(_Rule):
    action: Literal["usage_rollup"]
    span: Condition
    descendant: Condition
    usage_prefix: str = "gen_ai.usage."
    rollup_prefix: str = "agentic_observability_aws.rollup.usage."


Rule = Annotated[
    RenameRule | RemoveRule | ProviderFixupRule | UsageRollupRule,
    Field(discriminator="action"),
]


class MappingFile(_Model):
    schema_version: Literal[1]
    target: Annotated[str, Field(pattern=r"^[a-z0-9\-]+@[0-9A-Za-z.\-+]+$")]
    sources: dict[str, SourceSpec]
    rules: list[Rule]

    @model_validator(mode="after")
    def _consistent(self) -> MappingFile:
        ids = [r.id for r in self.rules]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            raise ValueError(f"duplicate rule ids: {sorted(dupes)}")
        for r in self.rules:
            unknown = r.source_names - self.sources.keys()
            if unknown:
                raise ValueError(
                    f"rule {r.id}: applies_to names undeclared sources {sorted(unknown)}"
                )
        return self


class MappingError(ValueError):
    """A mapping file is missing or does not match the schema."""


def parse_mapping(data: Any, origin: str = "<data>") -> MappingFile:
    try:
        return MappingFile.model_validate(data)
    except ValidationError as e:
        raise MappingError(f"{origin}: invalid mapping file:\n{e}") from e


def load_mapping_file(path: str | Path) -> MappingFile:
    p = Path(path)
    if not p.exists():
        raise MappingError(f"mapping file not found: {p}")
    return parse_mapping(yaml.safe_load(p.read_text(encoding="utf-8")), str(p))


@cache
def load_mapping(profile: str = DEFAULT_MAPPING) -> MappingFile:
    """Load a mapping by profile name (``otel-genai@0.1.0``) or by path."""
    return load_mapping_file(mapping_path(profile))


def mapping_json_schema() -> dict[str, Any]:
    schema = MappingFile.model_json_schema(by_alias=True)
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = (
        "https://github.com/aws-ai-observability/dev-tools/specifications/"
        "telemetry-schemas/attribute-mapping.schema.json"
    )
    schema["title"] = "agentic-observability-aws attribute mapping file"
    return schema
