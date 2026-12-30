from .base import Grade, Scheduled, Scheduler, State
from .fsrs import FSRSScheduler
from .sm2 import SM2Scheduler

SCHEDULERS: dict[str, Scheduler] = {s.name: s for s in (FSRSScheduler(), SM2Scheduler())}

__all__ = [
    "SCHEDULERS",
    "FSRSScheduler",
    "Grade",
    "SM2Scheduler",
    "Scheduled",
    "Scheduler",
    "State",
]
