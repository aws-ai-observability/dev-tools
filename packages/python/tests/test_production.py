"""Reference ECS task uses the real request schema without AWS credentials or calls."""

import json

from botocore.session import Session
from botocore.validate import validate_parameters
from conftest import REPO


def test_ecs_task_definition_contract() -> None:
    template = (REPO / "examples/production/ecs-task-definition.json").read_text()
    rendered = (
        template.replace("REPLACE_ACCOUNT_ID", "123456789012")
        .replace("REPLACE_REGION", "us-east-1")
        .replace("REPLACE_IMAGE_DIGEST", "a" * 64)
    )
    task = json.loads(rendered)
    service = Session().get_service_model("ecs")
    shape = service.operation_model("RegisterTaskDefinition").input_shape
    validate_parameters(task, shape)
    container = task["containerDefinitions"][0]
    assert container["readonlyRootFilesystem"] is True
    assert container["user"] == "65532:65532"
    assert container["linuxParameters"]["capabilities"]["drop"] == ["ALL"]
    assert task["taskRoleArn"] != task["executionRoleArn"]
    assert not container.get("secrets")
    assert "REPLACE_" not in rendered
