from typer.testing import CliRunner

import agentic_observability_aws
from agentic_observability_aws.cli import app


def test_version_is_string() -> None:
    assert isinstance(agentic_observability_aws.__version__, str)


def test_cli_version() -> None:
    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == agentic_observability_aws.__version__


def test_distribution_versions_match() -> None:
    import json

    import yaml
    from conftest import REPO

    npm = json.loads((REPO / "packages/typescript/package.json").read_text())
    lock = json.loads((REPO / "packages/typescript/package-lock.json").read_text())
    collector = yaml.safe_load((REPO / "collector/builder-config.yaml").read_text())
    version = agentic_observability_aws.__version__
    assert npm["version"] == lock["version"] == lock["packages"][""]["version"] == version
    assert collector["dist"]["version"] == version
    assert (
        f'export const VERSION = "{version}";'
        in (REPO / "packages/typescript/src/index.ts").read_text()
    )
