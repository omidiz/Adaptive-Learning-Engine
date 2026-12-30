"""Common interface of every memory scheduler.

Schedulers are pure: they take a state and a grade and return a new state. They
never read the clock or the database, so replaying a review log always gives the
same result, and offline benchmarks can run exactly the code the app runs.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum
from typing import Any, Protocol

State = dict[str, Any]
"""JSON-serialisable scheduler state."""


class Grade(IntEnum):
    AGAIN = 1
    HARD = 2
    GOOD = 3
    EASY = 4

    @property
    def is_correct(self) -> bool:
        return self is not Grade.AGAIN


@dataclass(frozen=True)
class Scheduled:
    state: State
    due_at: datetime


class Scheduler(Protocol):
    name: str
    version: str

    def initial_state(self) -> State: ...

    def review(self, state: State, grade: Grade, at: datetime) -> Scheduled: ...

    def predict_recall(self, state: State, at: datetime) -> float | None:
        """Probability of recall at `at`, or None if the model cannot give one."""
        ...
