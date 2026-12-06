"""Generate content-free v0.4 analysis goldens for Python/TypeScript parity; no network."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from agentic_observability_aws import analyze_behavior, load_otlp_json

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
TARGET = ROOT / "tests" / "golden" / "behavior@1"


def main() -> int:
    stale = []
    for fixture in sorted(FIXTURES.rglob("*.json")):
        target = TARGET / fixture.relative_to(FIXTURES)
        text = json.dumps(analyze_behavior(load_otlp_json(fixture)), sort_keys=True, indent=1) + "\n"
        if not target.exists() or target.read_text() != text:
            stale.append(target)
            if "--check" not in sys.argv:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text)
    if "--check" in sys.argv and stale:
        print(f"{len(stale)} stale behavior goldens", file=sys.stderr)
        return 1
    print(f"{len(stale)} behavior goldens {'stale' if '--check' in sys.argv else 'written'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
