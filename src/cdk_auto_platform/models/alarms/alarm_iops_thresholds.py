from enum import Enum

DEFAULT_IOPS_THRESHOLD = 3000


class AlarmIopsThresholds(Enum):
    DANGER = int(DEFAULT_IOPS_THRESHOLD * 0.7)
    WARNING = int(DEFAULT_IOPS_THRESHOLD * 0.5)

    @staticmethod
    def set_threshold(max_iops: int) -> type[Enum]:
        class NewAlarmIopsThresholds(Enum):
            DANGER = int(max_iops * 0.7)
            WARNING = int(max_iops * 0.5)

        return NewAlarmIopsThresholds
