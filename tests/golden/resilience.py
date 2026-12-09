"""Check content-free Python/TypeScript chaos report goldens (no network)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from agentic_observability_aws import Experiment, compare_experiment
from agentic_observability_aws.core.otlp_json import loads

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    stale = []
    for path in sorted((ROOT / "tests/chaos/cases").glob("*.json")):
        case = json.loads(path.read_text())
        report = compare_experiment(
            loads(json.dumps(case["otlp"])),
            Experiment.model_validate(case["experiment"]),
        )
        text = json.dumps(report, sort_keys=True, indent=2, allow_nan=False) + "\n"
        target = ROOT / "tests/golden/resilience@1" / path.name
        if not target.exists() or target.read_text() != text:
            stale.append(target)
            if "--check" not in sys.argv:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text)
    print(
        f"{len(stale)} resilience goldens {'stale' if '--check' in sys.argv else 'written'}"
    )
    return int(bool(stale) and "--check" in sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
