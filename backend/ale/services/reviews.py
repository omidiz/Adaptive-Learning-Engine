"""Choosing the next item, recording answers, and replaying the log."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, delete, func, select
from sqlalchemy.orm import Session

from ale.db.models import Deck, ExperimentAssignment, Item, MemoryState, ReviewEvent
from ale.engine.memory import SCHEDULERS, Grade

# Oldest due item first, then new items in file order. The rule must not look at
# which scheduler an item has, or it would favour one arm of the experiment.
POLICY = "due-then-new"
POLICY_VERSION = "1"
POLICY_PROPENSITY = 1.0  # deterministic


class Reason(StrEnum):
    DUE = "due"
    NEW = "new"


class ItemNotFound(Exception):
    pass


class NotDue(Exception):
    """The item was already answered, for example in another tab."""


class EventConflict(Exception):
    """The client reused an event id for a different answer."""


@dataclass(frozen=True)
class Queue:
    item: Item | None
    reason: Reason | None
    due: int
    new_left_today: int
    reviewed_today: int
    next_due_at: datetime | None


def start_of_day(now: datetime, tz: ZoneInfo) -> datetime:
    return now.astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0)


def get_queue(
    session: Session,
    user_id: int,
    now: datetime,
    tz: ZoneInfo,
    *,
    new_items_per_day: int,
    deck_id: int | None = None,
) -> Queue:
    scope: list[ColumnElement[bool]] = [Deck.user_id == user_id]
    if deck_id is not None:
        scope.append(Deck.id == deck_id)

    def items(*columns):
        return (
            select(*columns)
            .select_from(Item)
            .join(Deck, Deck.id == Item.deck_id)
            .outerjoin(MemoryState, MemoryState.item_id == Item.id)
            .where(*scope)
        )

    due, unseen, next_due_at = session.execute(
        items(
            func.count().filter(MemoryState.due_at <= now),
            func.count().filter(MemoryState.item_id.is_(None)),
            func.min(MemoryState.due_at).filter(MemoryState.due_at > now),
        )
    ).one()
    # The daily limit is about workload, so it counts new items across all decks.
    reviewed_today, new_today = session.execute(
        select(
            func.count(),
            func.count().filter(ReviewEvent.elapsed_days.is_(None)),
        ).where(
            ReviewEvent.user_id == user_id,
            ReviewEvent.reviewed_at >= start_of_day(now, tz),
        )
    ).one()
    new_left = min(unseen, max(0, new_items_per_day - new_today))

    item, reason = None, None
    if due:
        reason = Reason.DUE
        item = session.scalars(
            items(Item)
            .where(MemoryState.due_at <= now)
            .order_by(MemoryState.due_at, Item.id)
            .limit(1)
        ).one()
    elif new_left:
        reason = Reason.NEW
        item = session.scalars(
            items(Item).where(MemoryState.item_id.is_(None)).order_by(Item.id).limit(1)
        ).one()

    return Queue(item, reason, due, new_left, reviewed_today, next_due_at)


def record_review(
    session: Session,
    user_id: int,
    item_id: int,
    client_event_id: uuid.UUID,
    grade: Grade,
    duration_ms: int,
    now: datetime,
) -> ReviewEvent:
    """Store an answer and reschedule the item.

    Sending the same `client_event_id` again returns the first result, so a retry
    after a lost response never counts twice.
    """
    # Locks the item: concurrent answers to it are processed one after the other.
    item = session.scalars(
        select(Item)
        .join(Deck, Deck.id == Item.deck_id)
        .where(Item.id == item_id, Deck.user_id == user_id)
        .with_for_update(of=Item)
    ).one_or_none()
    if item is None:
        raise ItemNotFound

    existing = session.scalars(
        select(ReviewEvent).where(
            ReviewEvent.user_id == user_id, ReviewEvent.client_event_id == client_event_id
        )
    ).one_or_none()
    if existing is not None:
        if existing.item_id != item_id or existing.grade != grade:
            raise EventConflict
        return existing

    memory = session.get(MemoryState, item_id)
    if memory is not None and memory.due_at > now:
        raise NotDue

    scheduler = SCHEDULERS[item.assignment.scheduler]
    state = memory.state if memory else scheduler.initial_state()
    result = scheduler.review(state, grade, now)
    event = ReviewEvent(
        client_event_id=client_event_id,
        user_id=user_id,
        item_id=item_id,
        shown_at=now - timedelta(milliseconds=duration_ms),
        reviewed_at=now,
        duration_ms=duration_ms,
        grade=int(grade),
        is_correct=grade.is_correct,
        question_type=item.question_type,
        elapsed_days=(now - memory.last_reviewed_at) / timedelta(days=1) if memory else None,
        predicted_p=scheduler.predict_recall(state, now),
        scheduler=scheduler.name,
        scheduler_version=scheduler.version,
        policy=POLICY,
        policy_version=POLICY_VERSION,
        propensity=POLICY_PROPENSITY,
        next_due_at=result.due_at,
    )
    session.add(event)
    if memory is None:
        memory = MemoryState(item_id=item_id)
        session.add(memory)
    memory.state = result.state
    memory.due_at = result.due_at
    memory.last_reviewed_at = now
    session.flush()
    return event


def rebuild_memory_states(session: Session) -> int:
    """Recreate every memory state from the review log. Returns how many were built."""
    session.execute(delete(MemoryState))
    states: dict[int, MemoryState] = {}
    log = session.execute(
        select(ReviewEvent, ExperimentAssignment.scheduler)
        .join(ExperimentAssignment, ExperimentAssignment.item_id == ReviewEvent.item_id)
        .order_by(ReviewEvent.id)
    )
    for event, scheduler_name in log:
        scheduler = SCHEDULERS[scheduler_name]
        previous = states.get(event.item_id)
        result = scheduler.review(
            previous.state if previous else scheduler.initial_state(),
            Grade(event.grade),
            event.reviewed_at,
        )
        states[event.item_id] = MemoryState(
            item_id=event.item_id,
            state=result.state,
            due_at=result.due_at,
            last_reviewed_at=event.reviewed_at,
        )
    session.add_all(states.values())
    session.flush()
    return len(states)
