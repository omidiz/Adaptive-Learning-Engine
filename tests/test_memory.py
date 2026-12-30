from datetime import UTC, datetime, timedelta
from itertools import pairwise

import fsrs
import pytest

from ale.engine.memory import SCHEDULERS, FSRSScheduler, Grade, SM2Scheduler

T0 = datetime(2026, 1, 1, 9, tzinfo=UTC)


def run(scheduler, grades):
    """Review at each due time; return the scheduled delays and the final state."""
    state, at, delays = scheduler.initial_state(), T0, []
    for grade in grades:
        result = scheduler.review(state, grade, at)
        delays.append(result.due_at - at)
        state, at = result.state, result.due_at
    return delays, state


def test_sm2_good_reviews_follow_hand_computed_intervals():
    # Quality 4 leaves EF at 2.5: 1, 6, 6*2.5=15, 15*2.5=37.5 -> 38.
    delays, state = run(SM2Scheduler(), [Grade.GOOD] * 4)
    assert [d.days for d in delays] == [1, 6, 15, 38]
    assert state["ease"] == pytest.approx(2.5)


def test_sm2_easy_reviews_raise_ease():
    # EF: 2.6, 2.7, 2.8 -> 1, 6, ceil(6*2.8=16.8)=17.
    delays, state = run(SM2Scheduler(), [Grade.EASY] * 3)
    assert [d.days for d in delays] == [1, 6, 17]
    assert state["ease"] == pytest.approx(2.8)


def test_sm2_lapse_drills_then_restarts_without_changing_ease():
    delays, state = run(
        SM2Scheduler(), [Grade.GOOD] * 3 + [Grade.AGAIN, Grade.AGAIN, Grade.GOOD, Grade.GOOD]
    )
    ten_minutes = timedelta(minutes=10)
    assert delays[3:] == [ten_minutes, ten_minutes, timedelta(days=1), timedelta(days=6)]
    assert state["ease"] == pytest.approx(2.5)


def test_sm2_hard_lowers_ease_once_and_drills_until_good():
    delays, state = run(SM2Scheduler(), [Grade.HARD, Grade.HARD, Grade.GOOD])
    assert delays == [timedelta(minutes=10), timedelta(minutes=10), timedelta(days=1)]
    # One drop of 0.14; the same-session repeats do not count.
    assert state["ease"] == pytest.approx(2.36)


def test_sm2_ease_has_a_floor():
    _, state = run(SM2Scheduler(), [Grade.HARD, Grade.GOOD] * 20)
    assert state["ease"] == pytest.approx(1.3)


def test_fsrs_matches_reference_package():
    grades = [Grade.GOOD, Grade.GOOD, Grade.HARD, Grade.AGAIN, Grade.GOOD, Grade.EASY]
    reference = fsrs.Scheduler(enable_fuzzing=False)
    card = fsrs.Card()
    ours = FSRSScheduler()
    state, at = ours.initial_state(), T0
    for grade in grades:
        card, _ = reference.review_card(card, fsrs.Rating(int(grade)), at)
        result = ours.review(state, grade, at)
        assert result.due_at == card.due
        later = at + timedelta(days=5)
        assert ours.predict_recall(result.state, later) == reference.get_card_retrievability(
            card, later
        )
        state, at = result.state, result.due_at


def test_fsrs_recall_decays_and_hits_the_target_when_due():
    ours = FSRSScheduler(desired_retention=0.9)
    _, state = run(ours, [Grade.GOOD] * 4)
    last = datetime.fromisoformat(state["last_review"])
    curve = [ours.predict_recall(state, last + timedelta(days=d)) for d in range(0, 400, 7)]
    assert all(a > b for a, b in pairwise(curve))
    due = datetime.fromisoformat(state["due"])
    assert ours.predict_recall(state, due) == pytest.approx(0.9, abs=0.01)


@pytest.mark.parametrize("scheduler", SCHEDULERS.values(), ids=SCHEDULERS.keys())
def test_schedulers_are_deterministic_and_do_not_mutate_input(scheduler):
    grades = [Grade.GOOD, Grade.AGAIN, Grade.HARD, Grade.GOOD, Grade.EASY]
    assert run(scheduler, grades) == run(scheduler, grades)
    state = scheduler.review(scheduler.initial_state(), Grade.GOOD, T0).state
    before = dict(state)
    scheduler.review(state, Grade.AGAIN, T0 + timedelta(days=1))
    assert state == before


def test_unseen_items_have_no_prediction():
    assert all(s.predict_recall(s.initial_state(), T0) is None for s in SCHEDULERS.values())
