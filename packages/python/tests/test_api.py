"""Reviewable snapshots guard the supported package-root API at 1.x."""

import inspect
import json
from enum import EnumMeta

from conftest import REPO

import agentic_observability_aws as aoa


def test_public_api_signatures() -> None:
    surface: dict[str, list[dict[str, object]] | None] = {}
    for name in sorted(aoa.__all__):
        if name == "__version__":
            continue
        obj = getattr(aoa, name)
        try:
            if isinstance(obj, EnumMeta):
                surface[name] = None
            else:
                surface[name] = [
                    {"name": p.name, "kind": p.kind.name, "required": p.default is p.empty}
                    for p in inspect.signature(obj).parameters.values()
                ]
        except (TypeError, ValueError):
            surface[name] = None
    expected = json.loads((REPO / "tests/api/python.json").read_text())
    assert surface == expected
