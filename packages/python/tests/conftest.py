from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from agentic_observability_aws.core import otlp_json
from agentic_observability_aws.core.model import Span, TraceBatch

REPO = Path(__file__).resolve().parents[3]
FIXTURES = REPO / "tests" / "fixtures"
ALL_FIXTURES = sorted(p.relative_to(FIXTURES).as_posix() for p in FIXTURES.rglob("*.json"))
STRANDS_FIXTURES = [f for f in ALL_FIXTURES if f.startswith("strands/")]
MODES = ["default", "gen_ai_latest_experimental"]
# Fixtures were captured on 2026-11-28; the omni timestamp window is checked against this.
FIXTURE_NOW_NS = 1_795_860_000_000_000_000  # 2026-11-28T10:00:00Z


def load(name: str) -> TraceBatch:
    return otlp_json.load(FIXTURES / name)


def by_op(batch: TraceBatch, op: str) -> list[Span]:
    return [s for s in batch.spans() if s.operation == op]


def one(batch: TraceBatch, name: str) -> Span:
    (s,) = [s for s in batch.spans() if s.name == name]
    return s


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("AOA_INTEGRATION") == "1":
        return
    skip = pytest.mark.skip(reason="integration test: set AOA_INTEGRATION=1 (needs Docker)")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)


def docker_available() -> bool:
    return shutil.which("docker") is not None
