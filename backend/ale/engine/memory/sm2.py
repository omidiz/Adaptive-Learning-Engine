"""SM-2 (Wozniak, 1990), the classic spaced-repetition baseline.

Two points where implementations differ, and what this one does:

* A lapse (quality < 3) restarts the 1-day, 6-day sequence and leaves the
  E-Factor alone, as the original description says. Many ports lower it.
* Items graded below 4 are repeated in the same session until they reach 4. Those
  repeats only end the session's drilling; they never change the E-Factor.

SM-2 has no notion of recall probability, so `predict_recall` is always None.
"""

import math
from datetime import datetime, timedelta

from .base import Grade, Scheduled, State

FIRST_INTERVAL_DAYS = 1
SECOND_INTERVAL_DAYS = 6
MIN_EASE = 1.3
SAME_SESSION_DELAY = timedelta(minutes=10)

# The app has four grades and SM-2 has six quality levels.
_QUALITY = {Grade.AGAIN: 2, Grade.HARD: 3, Grade.GOOD: 4, Grade.EASY: 5}


class SM2Scheduler:
    name = "sm2"
    version = "1"

    def initial_state(self) -> State:
        return {"repetitions": 0, "interval_days": 0, "ease": 2.5, "drilling": False}

    def review(self, state: State, grade: Grade, at: datetime) -> Scheduled:
        quality = _QUALITY[grade]
        new = dict(state)

        if not state["drilling"]:
            if quality >= 3:
                new["ease"] = max(
                    MIN_EASE, state["ease"] + 0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02)
                )
                new["interval_days"] = _next_interval(
                    state["repetitions"], state["interval_days"], new["ease"]
                )
                new["repetitions"] = state["repetitions"] + 1
            else:
                new["interval_days"] = FIRST_INTERVAL_DAYS
                new["repetitions"] = 1

        new["drilling"] = quality < 4
        delay = SAME_SESSION_DELAY if new["drilling"] else timedelta(days=new["interval_days"])
        return Scheduled(state=new, due_at=at + delay)

    def predict_recall(self, state: State, at: datetime) -> float | None:
        return None


def _next_interval(repetitions: int, interval_days: int, ease: float) -> int:
    if repetitions == 0:
        return FIRST_INTERVAL_DAYS
    if repetitions == 1:
        return SECOND_INTERVAL_DAYS
    # Rounded up; the epsilon keeps float noise from adding a day (6 * 2.5 -> 15).
    return math.ceil(interval_days * ease - 1e-9)
