"""Generate OTel Collector ``transform`` processor statements from a mapping file (V-12, ADR-0003).

OTTL runs on one span at a time, so rules that need other spans are only partly expressible:

* ``rename`` and ``remove``: fully expressible.
* ``provider_fixup``: the ``request_model`` derivation and the removal fallback are expressible;
  ``child_provider`` (look at a child span) is not, so in Collector mode a Strands chat span whose
  model ID does not identify the provider loses the attribute instead of inheriting it.
* ``usage_rollup`` and root ``session.id`` enrichment: not expressible; SDK and CLI only.
"""

from __future__ import annotations

import re
from pathlib import Path

from agentic_observability_aws.processors.normalizer.mapping import (
    ChildProviderDerivation,
    MappingFile,
    ProviderFixupRule,
    RemoveRule,
    RenameRule,
    RequestModelDerivation,
    UsageRollupRule,
    load_mapping,
)

PROCESSOR = "transform/genai"
BEGIN = "  # BEGIN generated: transform/genai"
END = "  # END generated: transform/genai"


def _lit(s: object) -> str:
    if isinstance(s, bool):
        return "true" if s else "false"
    if isinstance(s, int):
        return str(s)
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _attr(name: str) -> str:
    return f"attributes[{_lit(name)}]"


def _scope_condition(mapping: MappingFile, sources: frozenset[str]) -> str:
    prefixes = sorted(p for s in sources for p in mapping.sources[s].scope_name_prefixes)
    regex = "^(" + "|".join(re.escape(p) for p in prefixes) + ")"
    return f"IsMatch(instrumentation_scope.name, {_lit(regex)})"


def statements(mapping: MappingFile) -> list[str]:
    """OTTL statements, interleaved with ``# comment`` lines for rules that cannot be expressed."""
    out: list[str] = []
    for rule in mapping.rules:
        scope = _scope_condition(mapping, rule.source_names)
        out.append(f"# {rule.id} ({rule.action})")
        if isinstance(rule, RenameRule):
            src, dst = _attr(rule.from_), _attr(rule.to)
            guard = f"{src} != nil" + (
                "" if rule.on_conflict == "keep_source" else f" and {dst} == nil"
            )
            out.append(f"set({dst}, {src}) where {guard} and {scope}")
            out.append(f"delete_key(attributes, {_lit(rule.from_)}) where {scope}")
        elif isinstance(rule, RemoveRule):
            for a in rule.attributes:
                out.append(f"delete_key(attributes, {_lit(a)}) where {scope}")
        elif isinstance(rule, ProviderFixupRule):
            key = rule.when.attribute
            when = f"{_attr(key)} == {_lit(rule.when.equals)}"
            op = _attr("gen_ai.operation.name")
            not_model = " and ".join(f"{op} != {_lit(o)}" for o in rule.model_operations)
            out.append(
                f"delete_key(attributes, {_lit(key)}) where {when} and {not_model} and {scope}"
            )
            for d in rule.derive:
                if isinstance(d, RequestModelDerivation):
                    model = _attr("gen_ai.request.model")
                    out.append(
                        f"set({_attr(key)}, {_lit(d.provider)}) where {when} and {model} != nil "
                        f"and IsMatch({model}, {_lit(d.matches)}) and {scope}"
                    )
                elif isinstance(d, ChildProviderDerivation):
                    out.append("# child_provider derivation needs child spans: SDK and CLI only")
            out.append(f"delete_key(attributes, {_lit(key)}) where {when} and {scope}")
        elif isinstance(rule, UsageRollupRule):
            out.append("# needs descendant spans: not expressible in OTTL; SDK and CLI only")
    out.append("# enrich-root-session-id: needs descendant spans; SDK and CLI only")
    return out


def render(mapping: MappingFile, *, profile: str) -> str:
    """The ``transform/genai`` processor block, indented to sit under ``processors:``."""
    lines = [
        BEGIN,
        f"  # From specifications/attribute-mappings/{profile}.yaml by",
        "  # `agentic-observability-aws collector ottl --write`. Do not edit by hand.",
        f"  {PROCESSOR}:",
        "    error_mode: ignore",
        "    trace_statements:",
        "      - context: span",
        "        statements:",
    ]
    for st in statements(mapping):
        if st.startswith("#"):
            lines.append(f"          {st}")
        else:
            lines.append(f"          - {_yaml_scalar(st)}")
    lines.append(END)
    return "\n".join(lines) + "\n"


def _yaml_scalar(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def render_for(profile: str) -> str:
    return render(load_mapping(profile), profile=profile)


def splice(config_text: str, block: str) -> str:
    """Replace the generated region of a Collector config with ``block``."""
    start = config_text.find(BEGIN)
    end = config_text.find(END)
    if start < 0 or end < 0 or end < start:
        raise ValueError(f"config has no '{BEGIN.strip()}' … '{END.strip()}' region")
    return config_text[:start] + block + config_text[end + len(END) + 1 :]


def write(config: Path, profile: str) -> bool:
    """Update ``config`` in place. Returns True when the file changed."""
    text = config.read_text(encoding="utf-8")
    updated = splice(text, render_for(profile))
    if updated != text:
        config.write_text(updated, encoding="utf-8")
        return True
    return False
