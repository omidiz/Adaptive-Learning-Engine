"""Adapter around the reference `fsrs` package."""

from datetime import datetime
from importlib.metadata import version as package_version
from typing import Any

import fsrs

from .base import Grade, Scheduled, State


class FSRSScheduler:
    name = "fsrs"

    def __init__(self, desired_retention: float = 0.9) -> None:
        # Fuzz draws from the global RNG, which would make replays diverge.
        self._scheduler = fsrs.Scheduler(desired_retention=desired_retention, enable_fuzzing=False)
        self.version = f"{package_version('fsrs')}/r{desired_retention:g}"

    def initial_state(self) -> State:
        return {}

    def review(self, state: State, grade: Grade, at: datetime) -> Scheduled:
        card, _ = self._scheduler.review_card(_to_card(state), fsrs.Rating(int(grade)), at)
        new = card.to_dict()
        # The database already knows the item; an id here would be a second truth.
        del new["card_id"]
        return Scheduled(state=dict(new), due_at=card.due)

    def predict_recall(self, state: State, at: datetime) -> float | None:
        """Recall probability, or None before the first review.

        FSRS counts whole elapsed days, so this is 1.0 on the day of the last
        review. Exclude same-day reviews when scoring its predictions.
        """
        if not state:
            return None
        return self._scheduler.get_card_retrievability(_to_card(state), at)


def _to_card(state: State) -> fsrs.Card:
    if not state:
        return fsrs.Card(card_id=0)
    card: dict[str, Any] = {"card_id": 0, **state}
    return fsrs.Card.from_dict(card)
