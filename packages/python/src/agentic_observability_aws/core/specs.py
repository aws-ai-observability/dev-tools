"""Locate the ``specifications/`` data files (ADR-0003).

Wheels ship a copy under ``agentic_observability_aws/_specifications``. Source checkouts and
editable installs read the repository's ``specifications/`` directory. The environment variable
``AGENTIC_OBSERVABILITY_AWS_SPECIFICATIONS`` overrides both.
"""

from __future__ import annotations

import os
from functools import cache
from pathlib import Path

ENV_VAR = "AGENTIC_OBSERVABILITY_AWS_SPECIFICATIONS"


@cache
def specifications_dir() -> Path:
    override = os.environ.get(ENV_VAR)
    if override:
        return Path(override)
    here = Path(__file__).resolve()
    packaged = here.parents[1] / "_specifications"
    if (packaged / "attribute-mappings").is_dir():
        return packaged
    for parent in here.parents:
        candidate = parent / "specifications"
        if (candidate / "attribute-mappings").is_dir():
            return candidate
    raise FileNotFoundError(
        f"specifications directory not found; set {ENV_VAR} to the repository's specifications/"
    )


def mapping_path(profile: str) -> Path:
    """``otel-genai@0.1.0`` → ``.../attribute-mappings/otel-genai@0.1.0.yaml``.

    An existing ``.yaml`` path is returned unchanged.
    """
    p = Path(profile)
    if p.suffix in (".yaml", ".yml") and p.exists():
        return p
    return specifications_dir() / "attribute-mappings" / f"{profile}.yaml"


def available_mappings() -> list[str]:
    return sorted(p.stem for p in (specifications_dir() / "attribute-mappings").glob("*.yaml"))


DEFAULT_MAPPING = "otel-genai@0.1.0"
