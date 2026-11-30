"""Golden outputs shared by the Python and TypeScript SDKs (backlog T-06).

For every fixture under tests/fixtures, runs the Python pipeline stages that both SDKs implement
(normalize, root session.id enrichment, tool-argument fingerprints, default redaction) and writes
the result and the change report to tests/golden/<mapping>/<fixture path>. The TypeScript tests
check that their pipeline produces the same spans and changes; the Python tests check that these
files are current.

    packages/python/.venv/bin/python tests/golden/generate.py          # write
    packages/python/.venv/bin/python tests/golden/generate.py --check  # exit 1 if stale
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from agentic_observability_aws.core import otlp_json
from agentic_observability_aws.core.specs import DEFAULT_MAPPING
from agentic_observability_aws.processors.normalizer.engine import Report
from agentic_observability_aws.processors.pipeline import Pipeline, PipelineConfig

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
GOLDEN = ROOT / "tests" / "golden" / DEFAULT_MAPPING

CONFIG = {
    "mapping": DEFAULT_MAPPING,
    "normalize": True,
    "enrich_session": True,
    "fingerprint_tools": True,
    "redaction": "default",
}


def fixtures() -> list[Path]:
    return sorted(FIXTURES.rglob("*.json"))


def render(fixture: Path) -> str:
    pipeline = Pipeline(
        PipelineConfig(
            mapping=DEFAULT_MAPPING,
            classify_errors=False,
            failure_taxonomy=False,
            cost=False,
        )
    )
    report = Report()
    batch = pipeline.process_batch(otlp_json.load(fixture), report)
    golden: dict[str, Any] = {
        "fixture": fixture.relative_to(FIXTURES).as_posix(),
        "config": CONFIG,
        "changes": [c.to_dict() for c in report.changes],
        "output": otlp_json.to_dict(batch),
    }
    return json.dumps(golden, indent=1, sort_keys=True) + "\n"


def expected() -> dict[Path, str]:
    return {GOLDEN / f.relative_to(FIXTURES): render(f) for f in fixtures()}


def main(argv: list[str]) -> int:
    want = expected()
    stale = [p for p, text in want.items() if not p.exists() or p.read_text() != text]
    extra = [p for p in GOLDEN.rglob("*.json") if p not in want] if GOLDEN.exists() else []
    if "--check" in argv:
        for p in stale + extra:
            print(f"out of date: {p.relative_to(ROOT)}", file=sys.stderr)
        return 1 if stale or extra else 0
    for p in extra:
        p.unlink()
    for p in stale:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(want[p])
    print(f"{len(stale)} written, {len(extra)} removed, {len(want)} golden files", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
