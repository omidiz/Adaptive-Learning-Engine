import random
import threading
import uuid
from datetime import datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from ale.config import Settings
from ale.db.models import ExperimentAssignment, MemoryState, ReviewEvent
from ale.db.session import session_factory
from ale.services import progress
from ale.services.reviews import rebuild_memory_states
from helpers import answer, next_item, upload


def test_migrations_match_models(migrated, alembic_config):
    command.check(alembic_config)


def test_import_is_idempotent_and_reports_problems(client):
    first = upload(client, "a,1\nb,2\nb,2\nc,\n").json()
    assert (first["imported"], first["duplicates"]) == (2, 1)
    assert first["skipped"] == [{"line": 4, "reason": "missing_answer"}]
    second = upload(client, "a,1\nb,2\nd,4\n").json()
    assert (second["imported"], second["duplicates"]) == (1, 2)
    assert second["deck_id"] == first["deck_id"]
    [deck] = client.get("/api/decks").json()
    assert (deck["items"], deck["started"], deck["due"]) == (3, 0, 0)


@pytest.mark.parametrize(
    ("data", "code"), [(b"", "empty"), (b"only a question,\n", "no_valid_rows")]
)
def test_rejected_import_creates_no_deck(client, data, code):
    response = upload(client, data)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == code
    assert client.get("/api/decks").json() == []


def test_import_validates_deck_name_and_domain(client):
    assert upload(client, "a,1", deck="   ").status_code == 422
    assert upload(client, "a,1", domain="cooking").status_code == 422


def test_experiment_assignment_is_balanced_and_logged(client):
    upload(client, 41)
    with session_factory()() as session:
        rows = session.scalars(
            select(ExperimentAssignment).order_by(ExperimentAssignment.item_id)
        ).all()
    arms = [row.scheduler for row in rows]
    assert {row.propensity for row in rows} == {0.5}
    assert all({a, b} == {"fsrs", "sm2"} for a, b in zip(arms[:40:2], arms[1:40:2], strict=True))


class TestExperimentOff:
    @pytest.fixture
    def settings(self):
        return Settings(_env_file=None, experiment_enabled=False)

    def test_everything_uses_fsrs(self, client):
        upload(client, 10)
        with session_factory()() as session:
            rows = session.scalars(select(ExperimentAssignment)).all()
        assert {(row.scheduler, row.propensity) for row in rows} == {("fsrs", 1.0)}
        assert client.get("/api/progress").json()["experiment_items"] == {}


def test_queue_does_not_reveal_scheduler_or_prediction(client):
    upload(client, 1)
    assert "fsrs" not in str(next_item(client)) and "sm2" not in str(next_item(client))
    assert set(next_item(client)["item"]) == {
        "id",
        "deck_name",
        "domain",
        "question_type",
        "prompt",
        "answer",
        "choices",
        "explanation",
        "document_id",
        "source_page",
        "source_quote",
    }


def test_review_moves_item_out_of_queue_until_due(client, clock):
    upload(client, 1)
    queue = next_item(client)
    assert (queue["reason"], queue["new_left_today"]) == ("new", 1)
    result = answer(client, queue["item"]["id"], grade=4).json()
    assert set(result) == {"reviewed_at", "next_due_at"}
    due_at = datetime.fromisoformat(result["next_due_at"])
    assert due_at >= clock.now + timedelta(days=1)

    queue = next_item(client)
    assert queue["item"] is None
    assert queue["reviewed_today"] == 1
    assert datetime.fromisoformat(queue["next_due_at"]) == due_at

    clock.now = due_at
    queue = next_item(client)
    assert (queue["reason"], queue["due"]) == ("due", 1)


def test_event_records_what_the_system_believed(client, clock):
    upload(client, 2)
    for _ in range(2):
        answer(client, next_item(client)["item"]["id"], grade=4)
    clock.advance(days=30)
    for _ in range(2):
        answer(client, next_item(client)["item"]["id"], grade=1)
    with session_factory()() as session:
        events = session.scalars(select(ReviewEvent).order_by(ReviewEvent.id)).all()
    assert all(e.elapsed_days is None and e.predicted_p is None for e in events[:2])
    later = {e.scheduler: e for e in events[2:]}
    assert later["sm2"].predicted_p is None
    assert 0 < later["fsrs"].predicted_p < 0.9
    assert later["fsrs"].elapsed_days == 30
    assert not later["fsrs"].is_correct
    assert later["fsrs"].reviewed_at - later["fsrs"].shown_at == timedelta(seconds=4)
    assert later["fsrs"].policy == "due-then-new"


def test_typed_answer_is_checked_and_stored_with_the_learners_own_grade(client):
    rows = "#separator:tab\n#html:false\n{{c1::Sodium}} enters first\t\n"
    upload(client, rows)
    item_id = next_item(client)["item"]["id"]
    url = f"/api/review/{item_id}"
    assert client.post(f"{url}/check", json={"typed_answer": " sodium "}).json() == {
        "correct": True
    }
    assert client.post(f"{url}/check", json={"typed_answer": "a\x00"}).status_code == 422
    assert client.post("/api/review/999/check", json={"typed_answer": "a"}).status_code == 404
    body = {"client_event_id": str(uuid.uuid4()), "grade": 2, "duration_ms": 1}
    assert client.post(url, json=body | {"typed_answer": "natrium"}).status_code == 200
    with session_factory()() as session:
        [event] = session.scalars(select(ReviewEvent)).all()
    assert (event.typed_answer, event.auto_correct, event.grade) == ("natrium", False, 2)


def test_resending_an_answer_counts_once(client):
    upload(client, 1)
    item_id = next_item(client)["item"]["id"]
    event_id = uuid.uuid4()
    first, second = (answer(client, item_id, event_id=event_id) for _ in range(2))
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert next_item(client)["reviewed_today"] == 1
    conflict = answer(client, item_id, grade=1, event_id=event_id)
    assert conflict.json()["detail"]["code"] == "event_conflict"


def test_concurrent_answers_from_two_tabs_count_once(client):
    upload(client, 1)
    item_id = next_item(client)["item"]["id"]
    codes = []
    threads = [
        threading.Thread(target=lambda: codes.append(answer(client, item_id, 4).status_code))
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(codes) == [200, 409, 409, 409]


def test_invalid_answers(client):
    upload(client, 1)
    item_id = next_item(client)["item"]["id"]
    assert answer(client, 999).status_code == 404
    assert answer(client, item_id, grade=5).status_code == 422


def test_daily_limit_resets_at_local_midnight(client, clock, settings):
    upload(client, 45)
    tehran = {"X-Timezone": "Asia/Tehran"}

    def new_left():
        return client.get("/api/review/next", headers=tehran).json()["new_left_today"]

    clock.now = datetime.fromisoformat("2026-01-01T20:00:00+00:00")  # 23:30 in Tehran
    for _ in range(settings.new_items_per_day):
        answer(client, next_item(client)["item"]["id"], grade=4)
    assert new_left() == 0
    clock.advance(hours=1)  # after midnight in Tehran, still the same day in UTC
    assert new_left() == settings.new_items_per_day
    assert next_item(client)["new_left_today"] == 0


def test_deck_filter(client):
    upload(client, "a,1", deck="A")
    deck_b = upload(client, "b,2", deck="B").json()["deck_id"]
    assert next_item(client)["item"]["prompt"] == "a"
    assert next_item(client, deck_id=deck_b)["item"]["prompt"] == "b"


def test_replaying_the_log_restores_identical_states(client, clock):
    upload(client, 12)
    rng = random.Random(7)
    for _ in range(40):
        while item := next_item(client)["item"]:
            answer(client, item["id"], grade=rng.choice([1, 2, 3, 3, 3, 4]))
            clock.advance(seconds=rng.randint(3, 90))
        clock.advance(hours=rng.choice([1, 9, 30]))

    def snapshot(session):
        return {
            m.item_id: (m.state, m.due_at, m.last_reviewed_at)
            for m in session.scalars(select(MemoryState))
        }

    with session_factory()() as session:
        before = snapshot(session)
        reviews = len(session.scalars(select(ReviewEvent)).all())
    assert len(before) == 12 and reviews > 60
    with session_factory().begin() as session:
        assert rebuild_memory_states(session) == 12
    with session_factory()() as session:
        assert snapshot(session) == before


def test_review_log_cannot_be_edited(client):
    upload(client, 1)
    answer(client, next_item(client)["item"]["id"])
    with (
        pytest.raises(DBAPIError, match="append-only"),
        session_factory().begin() as session,
    ):
        session.execute(text("UPDATE review_events SET grade = 4"))


def test_progress_on_empty_database(client):
    data = client.get("/api/progress").json()
    assert (data["items"], data["reviews"]) == (0, 0)
    assert (len(data["history"]), len(data["forecast"])) == (30, 14)
    assert data["calibration"]["actual"] is None


def test_progress_counts_overdue_items_as_today(client, clock):
    upload(client, 4)
    for grade in (4, 4, 4, 1):
        answer(client, next_item(client)["item"]["id"], grade=grade)
    data = client.get("/api/progress").json()
    assert data["history"][-1] == {"day": "2026-01-01", "count": 4, "correct": 3}
    assert data["experiment_items"] == {"fsrs": 2, "sm2": 2}
    clock.advance(days=60)
    data = client.get("/api/progress").json()
    assert data["forecast"][0] == {"day": "2026-03-02", "count": 4, "correct": None}
    assert sum(day["count"] for day in data["history"]) == 0


def test_calibration_needs_enough_reviews_and_ignores_same_day_ones(client, clock, monkeypatch):
    monkeypatch.setattr(progress, "MIN_CALIBRATION_REVIEWS", 3)
    upload(client, 12)
    for _ in range(12):
        answer(client, next_item(client)["item"]["id"], grade=1)
    clock.advance(minutes=15)
    while item := next_item(client)["item"]:
        answer(client, item["id"], grade=4)
    assert client.get("/api/progress").json()["calibration"]["reviews"] == 0
    clock.advance(days=40)
    while item := next_item(client)["item"]:
        answer(client, item["id"], grade=4)
    result = client.get("/api/progress").json()["calibration"]
    assert result["reviews"] == 6
    assert result["actual"] == 1 and result["actual_low"] < 1
    assert 0 < result["predicted"] < 1


def test_wilson_interval_matches_published_value():
    # 81/263: Newcombe (1998), table I, method 3.
    low, high = progress.wilson_interval(81, 263)
    assert (round(low, 4), round(high, 4)) == (0.2553, 0.3662)
