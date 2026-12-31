from abc import ABC
from enum import Enum
from typing import Optional
from aws_cdk import aws_cloudwatch as cloudwatch, aws_logs as logs


class DrawableService(ABC):  # noqa: B024 - A subclass outside the package can declare abstract methods.
    def __init__(
        self,
        service_type: Enum,
        metrics: list[cloudwatch.Metric],
        log_group: Optional[logs.LogGroup] = None,
    ):
        self.service_type = service_type
        self.metrics = metrics
        self.log_group = log_group
