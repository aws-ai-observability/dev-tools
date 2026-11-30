"""T-06: the golden files the TypeScript SDK is tested against are current."""

from __future__ import annotations

import importlib.util

from conftest import REPO


def test_golden_files_are_current() -> None:
    spec = importlib.util.spec_from_file_location(
        "golden", REPO / "tests" / "golden" / "generate.py"
    )
    assert spec is not None and spec.loader is not None
    golden = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(golden)
    assert golden.main(["--check"]) == 0, "run: python tests/golden/generate.py"
    assert len(golden.fixtures()) >= 14
