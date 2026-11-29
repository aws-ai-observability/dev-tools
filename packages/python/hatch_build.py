"""Ship the repository's specifications/ data files inside the package (ADR-0003).

Source tree: specifications/ is two levels up (repository root). The sdist carries a copy at its
root, so a wheel built from the sdist (what ``uv build`` does) finds it there.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

SUBDIRS = (
    "attribute-mappings",
    "pricing",
    "reliability-models",
    "semantic-conventions",
    "telemetry-schemas",
)


class SpecificationsHook(BuildHookInterface):  # type: ignore[type-arg]
    PLUGIN_NAME = "custom"

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        root = Path(self.root)
        for candidate in (root / "specifications", root.parent.parent / "specifications"):
            if (candidate / "attribute-mappings").is_dir():
                break
        else:
            raise RuntimeError("specifications/ not found next to or above the package")
        prefix = (
            "agentic_observability_aws/_specifications"
            if self.target_name == "wheel"
            else "specifications"
        )
        for sub in SUBDIRS:
            build_data["force_include"][str(candidate / sub)] = f"{prefix}/{sub}"
