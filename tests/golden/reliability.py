"""Generate/check shared reliability counter, gate and AWS request goldens, offline."""
import json
import sys
from pathlib import Path

from agentic_observability_aws import ReliabilityConfig, application_signals_slo, evaluate_gate
from agentic_observability_aws.core.otlp_json import loads

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    stale = []
    for path in sorted((ROOT / 'tests/reliability/cases').glob('*.json')):
        case = json.loads(path.read_text())
        cfg = ReliabilityConfig.model_validate(case['config'])
        report = {
            'gate': evaluate_gate(loads(json.dumps(case['otlp'])), cfg),
            'slo': application_signals_slo(cfg),
        }
        text = json.dumps(report, sort_keys=True, indent=2, allow_nan=False) + '\n'
        target = ROOT / 'tests/golden/reliability@1' / path.name
        if not target.exists() or target.read_text() != text:
            stale.append(target)
            if '--check' not in sys.argv:
                target.write_text(text)
    schema_target = ROOT / 'specifications/telemetry-schemas/reliability-config.schema.json'
    schema_text = json.dumps(ReliabilityConfig.model_json_schema(), sort_keys=True, indent=2) + '\n'
    if not schema_target.exists() or schema_target.read_text() != schema_text:
        stale.append(schema_target)
        if '--check' not in sys.argv:
            schema_target.write_text(schema_text)
    print(f'{len(stale)} reliability goldens stale' if '--check' in sys.argv else f'{len(stale)} reliability goldens written')
    return int(bool(stale) and '--check' in sys.argv)


if __name__ == '__main__':
    raise SystemExit(main())
