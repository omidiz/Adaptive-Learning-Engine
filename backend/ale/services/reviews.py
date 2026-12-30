"""Choosing the next item, recording answers, and replaying the log."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, and_, delete, func, or_, select
from sqlalchemy.orm import Session

from ale.db.models import (
    Deck,
    Domain,
    ExperimentAssignment,
    Item,
    MemoryState,
    RetentionProbe,
    ReviewEvent,
)
from ale.engine.memory import SCHEDULERS, Grade
from ale.engine.questions import QuestionType, check_answer

# Oldest due item first, then new items in file order. The rule must not look at
# which scheduler an item has, or it would favour one arm of the experiment.
# Retention probes come before both, so that nothing refreshes an item before its test.
POLICY = "due-then-new"
POLICY_VERSION = "2"
POLICY_PROPENSITY = 1.0  # deterministic


# An item is probed once, this long after its first review. Later than the end of the
# window it is not probed at all: the answer would measure a different delay.
PROBE_AFTER = timedelta(days=30)
PROBE_WINDOW = timedelta(days=7)


class Reason(StrEnum):
    PROBE = "probe"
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
    due: int  # includes probes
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
            .outerjoin(RetentionProbe, RetentionProbe.item_id == Item.id)
            .where(*scope)
        )

    today = start_of_day(now, tz)
    probe = _probe_is_due(now, today)
    # A probe shows the answer, so the item's own review waits until tomorrow.
    rested = or_(RetentionProbe.item_id.is_(None), RetentionProbe.answered_at < today)
    due_review = and_(MemoryState.due_at <= now, rested)

    probes, due, unseen, next_due_at = session.execute(
        items(
            func.count().filter(probe),
            # An item waiting for its probe is asked once today, not twice.
            func.count().filter(due_review, ~probe),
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
            ReviewEvent.reviewed_at >= today,
        )
    ).one()
    new_left = min(unseen, max(0, new_items_per_day - new_today))

    item, reason = None, None
    if probes:
        reason = Reason.PROBE
        item = session.scalars(items(Item).where(probe).order_by(Item.id).limit(1)).one()
    elif due:
        reason = Reason.DUE
        item = session.scalars(
            items(Item).where(due_review).order_by(MemoryState.due_at, Item.id).limit(1)
        ).one()
    elif new_left:
        reason = Reason.NEW
        item = session.scalars(
            items(Item).where(MemoryState.item_id.is_(None)).order_by(Item.id).limit(1)
        ).one()

    return Queue(item, reason, probes + due, new_left, reviewed_today, next_due_at)


def _probe_is_due(now: datetime, today: datetime) -> ColumnElement[bool]:
    first_review = (
        select(ReviewEvent.reviewed_at)
        .where(ReviewEvent.item_id == Item.id, ReviewEvent.elapsed_days.is_(None))
        .correlate(Item)
        .scalar_subquery()
    )
    in_experiment = (
        select(ExperimentAssignment.item_id)
        .where(ExperimentAssignment.item_id == Item.id, ExperimentAssignment.propensity < 1)
        .correlate(Item)
        .exists()
    )
    return and_(
        RetentionProbe.item_id.is_(None),
        # Not after studying the same item earlier today.
        MemoryState.last_reviewed_at < today,
        first_review.between(now - PROBE_AFTER - PROBE_WINDOW, now - PROBE_AFTER),
        in_experiment,
    )


def record_probe(
    session: Session,
    user_id: int,
    item_id: int,
    client_event_id: uuid.UUID,
    grade: Grade,
    duration_ms: int,
    now: datetime,
    tz: ZoneInfo,
) -> None:
    """Store the answer to a retention probe. The item's schedule does not change."""
    _lock_item(session, user_id, item_id)
    existing = session.get(RetentionProbe, item_id)
    if existing is not None:
        if existing.client_event_id == client_event_id and existing.grade == grade:
            return
        raise NotDue

    times = session.execute(
        select(MemoryState.last_reviewed_at, ReviewEvent.reviewed_at)
        .select_from(Item)
        .join(MemoryState, MemoryState.item_id == Item.id)
        .join(
            ReviewEvent,
            and_(ReviewEvent.item_id == Item.id, ReviewEvent.elapsed_days.is_(None)),
        )
        .outerjoin(RetentionProbe, RetentionProbe.item_id == Item.id)
        .where(Item.id == item_id, _probe_is_due(now, start_of_day(now, tz)))
    ).one_or_none()
    if times is None:
        raise NotDue
    last_reviewed_at, first_reviewed_at = times
    session.add(
        RetentionProbe(
            item_id=item_id,
            client_event_id=client_event_id,
            shown_at=now - timedelta(milliseconds=duration_ms),
            answered_at=now,
            duration_ms=duration_ms,
            grade=int(grade),
            is_correct=grade.is_correct,
            first_reviewed_at=first_reviewed_at,
            last_reviewed_at=last_reviewed_at,
        )
    )
    session.flush()


def check_typed_answer(session: Session, user_id: int, item_id: int, typed: str) -> bool | None:
    item = session.scalars(
        select(Item)
        .join(Deck, Deck.id == Item.deck_id)
        .where(Item.id == item_id, Deck.user_id == user_id)
    ).one_or_none()
    if item is None:
        raise ItemNotFound
    return check_item(item, typed)


def check_item(item: Item, typed: str) -> bool | None:
    return check_answer(
        QuestionType(item.question_type),
        item.answer,
        item.accepted_answers,
        typed,
        is_code=item.deck.domain == Domain.PROGRAMMING,
    )


def _lock_item(session: Session, user_id: int, item_id: int) -> Item:
    """Concurrent answers to one item are then processed one after the other."""
    item = session.scalars(
        select(Item)
        .join(Deck, Deck.id == Item.deck_id)
        .where(Item.id == item_id, Deck.user_id == user_id)
        .with_for_update(of=Item)
    ).one_or_none()
    if item is None:
        raise ItemNotFound
    return item


def record_review(
    session: Session,
    user_id: int,
    item_id: int,
    client_event_id: uuid.UUID,
    grade: Grade,
    duration_ms: int,
    now: datetime,
    typed_answer: str | None = None,
) -> ReviewEvent:
    """Store an answer and reschedule the item.

    Sending the same `client_event_id` again returns the first result, so a retry
    after a lost response never counts twice.
    """
    item = _lock_item(session, user_id, item_id)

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
        typed_answer=typed_answer,
        auto_correct=None if typed_answer is None else check_item(item, typed_answer),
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
