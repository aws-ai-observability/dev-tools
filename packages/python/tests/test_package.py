from typer.testing import CliRunner

import agentic_observability_aws
from agentic_observability_aws.cli import app


def test_version_is_string() -> None:
    assert isinstance(agentic_observability_aws.__version__, str)


def test_cli_version() -> None:
    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == agentic_observability_aws.__version__
