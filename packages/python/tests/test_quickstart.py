"""V-14: every CLI command and every runnable Python block in docs/quickstart.md works."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest
from conftest import REPO
from typer.testing import CliRunner

from agentic_observability_aws.cli import app

QUICKSTART = REPO / "docs" / "quickstart.md"
TEXT = QUICKSTART.read_text()
BASH = [b for b in re.findall(r"```bash\n(.*?)```", TEXT, re.S)]
COMMANDS = [
    line.strip()
    for block in BASH
    for line in block.splitlines()
    if line.strip().startswith("agentic-observability-aws ")
]
RUNNABLE_PYTHON = re.findall(r"<!-- quickstart:run -->\n```python\n(.*?)```", TEXT, re.S)


def _workdir(tmp_path: Path) -> Path:
    (tmp_path / "tests").symlink_to(REPO / "tests")
    (tmp_path / "collector").symlink_to(REPO / "collector")
    return tmp_path


def test_quickstart_has_commands() -> None:
    assert len(COMMANDS) >= 8 and RUNNABLE_PYTHON


def test_quickstart_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(_workdir(tmp_path))
    runner = CliRunner()
    for command in COMMANDS:
        if "--conformance" in command:
            continue  # needs Weaver; covered by the integration test in test_weaver.py
        if "needs a Collector" in command:
            continue  # covered by the integration tests in test_collector_config.py
        expected = 0
        m = re.search(r"#\s*exits (\d+)", command)
        if m:
            expected = int(m.group(1))
            command = command[: m.start()].strip()
        args = shlex.split(command)[1:]
        result = runner.invoke(app, args)
        assert result.exit_code == expected, f"{command}\n{result.stdout}\n{result.stderr}"


@pytest.mark.parametrize("block", RUNNABLE_PYTHON)
def test_quickstart_python(block: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(_workdir(tmp_path))
    exec(compile(block, str(QUICKSTART), "exec"), {})  # noqa: S102 - our own documentation
