"""Numbers for the progress page."""

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Date, case, cast, func, select
from sqlalchemy.orm import Session

from ale.db.models import (
    Deck,
    ExperimentAssignment,
    Item,
    MemoryState,
    RetentionProbe,
    ReviewEvent,
)

from .reviews import start_of_day

HISTORY_DAYS = 30
FORECAST_DAYS = 14
# Below this the confidence interval is too wide to say anything about the model.
MIN_CALIBRATION_REVIEWS = 50


@dataclass(frozen=True)
class DayCount:
    day: date
    count: int
    correct: int | None = None


@dataclass(frozen=True)
class Calibration:
    """Predicted against actual recall, on reviews at least a day after the last one."""

    reviews: int
    required: int
    predicted: float | None = None
    actual: float | None = None
    actual_low: float | None = None
    actual_high: float | None = None


@dataclass(frozen=True)
class Progress:
    items: int
    started: int
    reviews: int
    history: list[DayCount]
    forecast: list[DayCount]
    calibration: Calibration
    experiment_items: dict[str, int]
    probes_answered: int


def get_progress(session: Session, user_id: int, now: datetime, tz: ZoneInfo) -> Progress:
    today_start = start_of_day(now, tz)
    today = today_start.date()

    items, started = session.execute(
        select(func.count(), func.count(MemoryState.item_id))
        .select_from(Item)
        .join(Deck, Deck.id == Item.deck_id)
        .outerjoin(MemoryState, MemoryState.item_id == Item.id)
        .where(Deck.user_id == user_id)
    ).one()
    reviews = session.scalar(
        select(func.count()).select_from(ReviewEvent).where(ReviewEvent.user_id == user_id)
    )

    review_day = cast(func.timezone(tz.key, ReviewEvent.reviewed_at), Date)
    first_day = today - timedelta(days=HISTORY_DAYS - 1)
    by_day = {
        day: (count, correct)
        for day, count, correct in session.execute(
            select(review_day, func.count(), func.count().filter(ReviewEvent.is_correct))
            .where(ReviewEvent.user_id == user_id, review_day >= first_day)
            .group_by(review_day)
        )
    }
    history = [
        DayCount(day, *by_day.get(day, (0, 0)))
        for day in (first_day + timedelta(days=i) for i in range(HISTORY_DAYS))
    ]

    due_day = cast(func.timezone(tz.key, MemoryState.due_at), Date)
    # Overdue items are today's work.
    work_day = case((due_day < today, today), else_=due_day)
    due_by_day = dict(
        session.execute(
            select(work_day, func.count())
            .select_from(MemoryState)
            .join(Item, Item.id == MemoryState.item_id)
            .join(Deck, Deck.id == Item.deck_id)
            .where(Deck.user_id == user_id, due_day < today + timedelta(days=FORECAST_DAYS))
            .group_by(work_day)
        ).all()
    )
    forecast = [
        DayCount(day, due_by_day.get(day, 0))
        for day in (today + timedelta(days=i) for i in range(FORECAST_DAYS))
    ]

    # Only counts per arm: comparing results before the experiment ends invites
    # stopping it at a lucky moment.
    experiment_items = dict(
        session.execute(
            select(ExperimentAssignment.scheduler, func.count())
            .join(Item, Item.id == ExperimentAssignment.item_id)
            .join(Deck, Deck.id == Item.deck_id)
            .where(Deck.user_id == user_id, ExperimentAssignment.propensity < 1)
            .group_by(ExperimentAssignment.scheduler)
            .order_by(ExperimentAssignment.scheduler)
        ).all()
    )

    return Progress(
        items=items,
        started=started,
        reviews=reviews or 0,
        history=history,
        forecast=forecast,
        calibration=_calibration(session, user_id),
        experiment_items=experiment_items,
        probes_answered=session.scalar(
            select(func.count())
            .select_from(RetentionProbe)
            .join(Item, Item.id == RetentionProbe.item_id)
            .join(Deck, Deck.id == Item.deck_id)
            .where(Deck.user_id == user_id)
        )
        or 0,
    )


def _calibration(session: Session, user_id: int) -> Calibration:
    n, predicted, correct = session.execute(
        select(
            func.count(),
            func.avg(ReviewEvent.predicted_p),
            func.count().filter(ReviewEvent.is_correct),
        ).where(
            ReviewEvent.user_id == user_id,
            ReviewEvent.predicted_p.is_not(None),
            ReviewEvent.elapsed_days >= 1,
        )
    ).one()
    if n < MIN_CALIBRATION_REVIEWS:
        return Calibration(reviews=n, required=MIN_CALIBRATION_REVIEWS)
    low, high = wilson_interval(correct, n)
    return Calibration(
        reviews=n,
        required=MIN_CALIBRATION_REVIEWS,
        predicted=predicted,
        actual=correct / n,
        actual_low=low,
        actual_high=high,
    )


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval of a proportion."""
    p = successes / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    scale = 1 + z * z / n
    return (centre - margin) / scale, (centre + margin) / scale
