from datetime import timedelta

import pytest
from sqlalchemy import select

from ale.config import Settings
from ale.db.models import MemoryState, RetentionProbe, ReviewEvent
from ale.db.session import session_factory
from helpers import answer, next_item, upload


@pytest.fixture
def studied(client, clock):
    """Two items, one per scheduler, first reviewed together at `clock.now`."""
    upload(client, 2)
    for _ in range(2):
        answer(client, next_item(client)["item"]["id"], grade=4)
    return clock.now


@pytest.mark.parametrize(
    ("delay", "asked"),
    [
        (timedelta(days=30, seconds=-1), False),
        (timedelta(days=30), True),
        (timedelta(days=37), True),
        (timedelta(days=37, seconds=1), False),
    ],
)
def test_probe_window(client, clock, studied, delay, asked):
    clock.now = studied + delay
    assert (next_item(client)["reason"] == "probe") is asked


def test_probe_is_logged_apart_and_leaves_the_schedule_alone(client, clock, studied):
    clock.advance(days=30)
    with session_factory()() as session:
        before = {m.item_id: (m.state, m.due_at) for m in session.scalars(select(MemoryState))}
    queue = next_item(client)
    assert (queue["reason"], queue["due"]) == ("probe", 2)
    for grade in (1, 3):
        assert answer(client, next_item(client)["item"]["id"], grade, probe=True).status_code == 204

    with session_factory()() as session:
        after = {m.item_id: (m.state, m.due_at) for m in session.scalars(select(MemoryState))}
        probes = session.scalars(select(RetentionProbe).order_by(RetentionProbe.item_id)).all()
        assert len(session.scalars(select(ReviewEvent)).all()) == 2
    assert after == before
    assert [p.is_correct for p in probes] == [False, True]
    assert {p.answered_at - p.first_reviewed_at for p in probes} == {timedelta(days=30)}
    assert client.get("/api/progress").json()["probes_answered"] == 2


def test_overdue_item_is_reviewed_the_day_after_its_probe(client, clock, studied):
    clock.advance(days=30)  # both items are also overdue
    for _ in range(2):
        answer(client, next_item(client)["item"]["id"], probe=True)
    assert next_item(client)["item"] is None
    clock.advance(days=1)
    queue = next_item(client)
    assert (queue["reason"], queue["due"]) == ("due", 2)


def test_no_probe_on_a_day_the_item_was_already_studied(client, clock, studied):
    clock.now = studied + timedelta(days=29, hours=20)  # 05:00, before the window opens
    for _ in range(2):
        assert next_item(client)["reason"] == "due"
        answer(client, next_item(client)["item"]["id"], grade=4)
    clock.now = studied + timedelta(days=30, hours=1)
    assert next_item(client)["reason"] is None
    clock.advance(days=1)
    assert next_item(client)["reason"] == "probe"


def test_probe_retry_counts_once_and_early_probe_is_refused(client, clock, studied):
    item_id = 1
    assert answer(client, item_id, probe=True).json()["detail"]["code"] == "not_due"
    clock.advance(days=30)
    event_id = "00000000-0000-0000-0000-000000000001"
    assert answer(client, item_id, 3, event_id, probe=True).status_code == 204
    assert answer(client, item_id, 3, event_id, probe=True).status_code == 204
    assert answer(client, item_id, 1, probe=True).status_code == 409
    assert answer(client, 999, probe=True).status_code == 404


class TestExperimentOff:
    @pytest.fixture
    def settings(self):
        return Settings(_env_file=None, experiment_enabled=False)

    def test_items_outside_the_experiment_are_not_probed(self, client, clock, studied):
        clock.advance(days=31)
        assert next_item(client)["reason"] == "due"
