from enum import Enum
from types import SimpleNamespace

from aws_cdk import aws_ecs as ecs
from aws_cdk import aws_ecs_patterns as ecs_patterns
from aws_cdk import aws_rds as rds

from cdk_auto_platform.build.trackable_services_builder import TrackableServicesBuilder
from cdk_auto_platform.models.compute.scaling_rule import ScalingRule
from cdk_auto_platform.models.database.rds_capacity import RdsCapacity


class Services(Enum):
    API = "api"
    WORKER = "worker"


class Instances(Enum):
    SMALL = "small"
    LARGE = "large"


def test_each_database_and_each_service_keeps_the_thresholds_of_its_own_capacity(stack, vpc):
    rules = {
        Services.API: ScalingRule(trigger_percent_cpu=15, trigger_percent_memory=20),
        Services.WORKER: ScalingRule(trigger_percent_cpu=35, trigger_percent_memory=30),
    }
    iops = {Instances.SMALL: 3000, Instances.LARGE: 12000}
    tenant = SimpleNamespace(
        ecs_fargate_blueprints={s: SimpleNamespace(scaling_rule=rule) for s, rule in rules.items()},
        rds_blueprints={d: SimpleNamespace(capacity=RdsCapacity(iops=value)) for d, value in iops.items()},
    )
    cluster = ecs.Cluster(stack, "Cluster", vpc=vpc)
    image = ecs_patterns.ApplicationLoadBalancedTaskImageOptions(image=ecs.ContainerImage.from_registry("nginx"))
    services = {
        s: ecs_patterns.ApplicationLoadBalancedFargateService(stack, s.value, cluster=cluster, task_image_options=image)
        for s in Services
    }
    databases = {
        d: rds.DatabaseInstance.from_database_instance_attributes(
            stack, d.value, instance_identifier=d.value, instance_endpoint_address="db", port=5432, security_groups=[]
        )
        for d in Instances
    }

    builder = TrackableServicesBuilder()
    builder._build_trackable_services(tenant, services, databases)

    # Read after the whole build, as ApplicationMonitoring does. The name of a threshold is part of the logical id.
    thresholds = {
        (t.service_type, t.metric.metric_name, t.threshold.name): t.threshold.value for t in builder.trackable_services
    }
    assert len(thresholds) == len(builder.trackable_services) == 28
    expected = {
        (Services.API, "CPUUtilization", "WARNING"): 15,
        (Services.API, "MemoryUtilization", "WARNING"): 20,
        (Services.WORKER, "CPUUtilization", "WARNING"): 35,
        (Services.WORKER, "MemoryUtilization", "WARNING"): 30,
    }
    for metric in ("ReadIOPS", "WriteIOPS"):
        expected |= {
            (Instances.SMALL, metric, "WARNING"): 1500,
            (Instances.SMALL, metric, "DANGER"): 2100,
            (Instances.LARGE, metric, "WARNING"): 6000,
            (Instances.LARGE, metric, "DANGER"): 8400,
        }
    # The CPU of a database has the default, not the scaling rule of a service.
    expected |= {(d, "CPUUtilization", "WARNING"): 25 for d in Instances}
    assert {key: thresholds[key] for key in expected} == expected
