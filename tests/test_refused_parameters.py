"""A parameter that is not valid is refused with ValueError. It was an assert, which `python -O` removes."""

import pytest
from aws_cdk import aws_lambda as lambda_

from cdk_auto_platform.models.blueprints.ecs_fargate_blueprint import EcsFargateBlueprint
from cdk_auto_platform.models.containers.ecs_fargate_types import EcsFargateTypes
from cdk_auto_platform.modules.events.cron_trigger.infrastructure import CronTrigger, CronTriggerParams
from cdk_auto_platform.modules.events.lambda_source.infrastructure import LambdaSourceParams, LambdaSourcePug
from cdk_auto_platform.modules.private.add_to_role_lambda.infrastructure import AddToRoleLambdaParams


@pytest.fixture
def function(stack) -> lambda_.Function:
    return lambda_.Function(
        stack, "Fn", runtime=lambda_.Runtime.PYTHON_3_12, handler="h.h", code=lambda_.Code.from_inline("pass")
    )


@pytest.mark.parametrize(
    "kind, missing",
    [(EcsFargateTypes.SERVICE, "scaling_rule"), (EcsFargateTypes.SCHEDULED_TASK, "desired_task_count")],
)
def test_a_blueprint_names_the_field_that_its_type_needs(kind, missing):
    with pytest.raises(ValueError, match=f"{missing} is required"):
        EcsFargateBlueprint(kind, None, [], [], None)


@pytest.mark.parametrize("missing", ["desired_task_count", "schedule"])
def test_a_service_has_no_fields_of_a_scheduled_task(missing):
    blueprint = EcsFargateBlueprint(EcsFargateTypes.SERVICE, None, [], [], None, scaling_rule=object())
    with pytest.raises(ValueError, match=f"{missing} is required"):
        getattr(blueprint, missing)


def test_a_scheduled_task_has_no_scaling_rule():
    blueprint = EcsFargateBlueprint(
        EcsFargateTypes.SCHEDULED_TASK, None, [], [], None, desired_task_count=1, schedule="cron(0 1 * * ? *)"
    )
    with pytest.raises(ValueError, match="scaling_rule is required"):
        _ = blueprint.scaling_rule


@pytest.mark.parametrize("objective", ["", "-", "with space", "Upper", "under_score", "123"])
def test_an_objective_that_cannot_be_a_name_is_refused(objective):
    with pytest.raises(ValueError, match="objective must have only"):
        AddToRoleLambdaParams(objective, None, [], [])


@pytest.mark.parametrize("objective", ["read", "read-2-tables"])
def test_a_valid_objective_is_kept(objective):
    assert AddToRoleLambdaParams(objective, None, [], []).objective == objective


def test_an_event_source_of_another_type_is_refused(function):
    with pytest.raises(ValueError, match="source must be an event source, got str"):
        LambdaSourcePug(LambdaSourceParams("queue", function))


def test_a_rule_target_of_another_type_is_refused(stack, tenant):
    with pytest.raises(ValueError, match="target must be a rule target, got str"):
        CronTrigger(stack, tenant, CronTriggerParams("job", "function", "cron(0 1 * * ? *)"))
