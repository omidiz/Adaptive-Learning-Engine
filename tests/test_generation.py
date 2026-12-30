import json

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from ale import judgements
from ale.api.app import app
from ale.api.deps import get_language_model
from ale.content.generate import UnreadableReply, parse_reply
from ale.content.llm import Estimate, GenerationFailed, Reply
from ale.content.packs import PACKS
from ale.db.models import (
    Concept,
    ConceptEdge,
    ExperimentAssignment,
    GenerationJob,
    Item,
    ItemConcept,
    ItemDraft,
)
from ale.db.session import session_factory
from ale.services import drafts
from ale.services.generation import fail_interrupted_jobs
from helpers import answer, next_item
from test_documents import scanned_pdf
from test_documents_api import add

QUOTES = {
    1: "نورون سلولی است که پیام عصبی را منتقل می‌کند",
    2: "Sodium channels open first, which depolarizes the membrane",
    3: "سیناپس محل ارتباط دو نورون است",
}


def question(about=2, **changes):
    return {
        "concept": "Action potential",
        "type": "recall",
        "prompt": f"Question about page {about}?",
        "answer": "Sodium",
        "choices": [],
        "accepted_answers": [],
        "explanation": "Because.",
        "page": about,
        "quote": QUOTES[about],
    } | changes


def reply(*questions, concepts=None):
    if concepts is None:
        concepts = [
            {"name": "Neuron", "description": "A cell", "prerequisites": []},
            {"name": "Action potential", "description": "A spike", "prerequisites": ["neuron"]},
        ]
    return json.dumps({"concepts": concepts, "questions": list(questions)}, ensure_ascii=False)


class FakeModel:
    name = "fake"

    def __init__(self, result):
        self.result, self.calls = result, []

    def is_available(self):
        return True

    def estimate(self, request, pdf, question_count):
        return Estimate(123, 0.1, 0.2)

    def generate(self, request, pdf):
        self.calls.append((request, pdf))
        if isinstance(self.result, Exception):
            raise self.result
        return Reply(self.result, "fake-1", 1000, 200, 0.5)


@pytest.fixture
def use_model(client):
    def use(result):
        model = FakeModel(result)
        app.dependency_overrides[get_language_model] = lambda: model
        return model

    return use


def start(client, mode="manual", first=1, last=3, count=20, document=None):
    document = document or add(client).json()["id"]
    body = {"mode": mode, "first_page": first, "last_page": last, "question_count": count}
    return client.post(f"/api/documents/{document}/jobs", json=body)


def finish(client, *questions, **options):
    """A manual job with its reply pasted; returns its details."""
    job = start(client, **options).json()
    pasted = client.post(f"/api/jobs/{job['id']}/reply", json={"text": reply(*questions)})
    assert pasted.status_code == 200, pasted.text
    return client.get(f"/api/jobs/{job['id']}").json()


def test_manual_request_and_attachment(client):
    job = start(client, first=2, last=3, count=7).json()
    assert job["status"] == "waiting"
    request = client.get(f"/api/jobs/{job['id']}/request").text
    assert "at most 7 questions" in request and "JSON Schema" in request
    assert "attached PDF" in request and "<material>" not in request
    pdf = client.get(f"/api/jobs/{job['id']}/pages.pdf")
    assert pdf.content.startswith(b"%PDF") and "attachment" in pdf.headers["content-disposition"]


def test_text_document_is_part_of_the_request(client):
    document = add(client, "نورون یک سلول است".encode(), "n.txt").json()["id"]
    job = start(client, document=document, last=1).json()
    request = client.get(f"/api/jobs/{job['id']}/request").text
    assert '<page number="1">\nنورون یک سلول است\n</page>' in request
    assert client.get(f"/api/jobs/{job['id']}/pages.pdf").status_code == 404


def test_reply_becomes_checked_drafts_and_nothing_enters_review(client):
    detail = finish(
        client,
        question(1),
        question(3, page=1),
        question(2, quote="Sodium channels never open at all"),
        question(2, type="expression", answer="1"),
        question(2, type="cloze", prompt="____ channels open first"),
    )
    assert [
        (d["verification"], d["status"], d["problem"], d["source_page"]) for d in detail["drafts"]
    ] == [
        ("found", "pending", None, 1),
        ("found", "pending", None, 3),
        ("not_found", "rejected", None, 2),
        ("found", "rejected", "type_not_allowed", 2),
        ("found", "pending", None, 2),
    ]
    assert detail["drafts"][4]["prompt"] == "[…] channels open first"
    assert [(e["prerequisite"], e["concept"]) for e in detail["edges"]] == [
        ("Neuron", "Action potential")
    ]
    assert next_item(client)["item"] is None


def test_page_numbers_are_relative_to_the_range(client):
    detail = finish(client, question(3, page=2, quote="not in there at all"), first=2, last=3)
    assert detail["drafts"][0]["source_page"] == 3


def test_scanned_pages_wait_for_a_person(client):
    document = add(client, scanned_pdf(), "scan.pdf").json()
    assert document["pages_without_text"] == 1
    detail = finish(client, question(1), document=document["id"], last=1)
    [draft] = detail["drafts"]
    assert (draft["verification"], draft["status"]) == ("unchecked", "pending")
    url = f"/api/jobs/{detail['job']['id']}/approve-found"
    assert client.post(url).json() == {"approved": 0}
    assert client.post(f"/api/drafts/{draft['id']}/approve").json()["status"] == "approved"


def test_approved_draft_is_reviewed_with_its_source(client):
    detail = finish(client, question(2, type="cloze", prompt="[…] enters", accepted_answers=["Na"]))
    [draft] = detail["drafts"]
    url = f"/api/drafts/{draft['id']}/approve"
    assert client.post(url).json()["status"] == "approved"
    assert client.post(url).status_code == 200, "approving twice is harmless"
    item = next_item(client)["item"]
    assert (item["source_page"], item["source_quote"]) == (2, QUOTES[2])
    check = client.post(f"/api/review/{item['id']}/check", json={"typed_answer": "na"})
    assert check.json() == {"correct": True}
    assert answer(client, item["id"]).status_code == 200
    with session_factory()() as session:
        assert len(session.scalars(select(Item)).all()) == 1
        [link] = session.scalars(select(ItemConcept)).all()
        assert session.get(Concept, link.concept_id).name == "Action potential"


def test_deleting_the_document_keeps_approved_items(client):
    detail = finish(client, question(2))
    client.post(f"/api/drafts/{detail['drafts'][0]['id']}/approve")
    client.delete(f"/api/documents/{detail['job']['document_id']}")
    item = next_item(client)["item"]
    assert (item["document_id"], item["source_quote"]) == (None, QUOTES[2])


def test_approve_all_found_takes_only_checked_drafts(client):
    detail = finish(
        client,
        question(1),
        question(2, answer="Potassium"),
        question(2, quote="an invented sentence"),
        question(2, type="cloze", prompt="no gap"),
    )
    jobs = f"/api/documents/{detail['job']['document_id']}/jobs"
    assert [job["pending"] for job in client.get(jobs).json()] == [2]
    url = f"/api/jobs/{detail['job']['id']}/approve-found"
    assert client.post(url).json() == {"approved": 2}
    assert [job["pending"] for job in client.get(jobs).json()] == [0]
    assert client.post(url).json() == {"approved": 0}
    [deck] = client.get("/api/decks").json()
    assert deck["items"] == 2


def test_items_approved_one_by_one_stay_balanced_between_schedulers(client):
    detail = finish(client, *(question(2, prompt=f"q{i}") for i in range(10)))
    for draft in detail["drafts"]:
        client.post(f"/api/drafts/{draft['id']}/approve")
    with session_factory()() as session:
        arms = session.scalars(
            select(ExperimentAssignment.scheduler).order_by(ExperimentAssignment.item_id)
        ).all()
    assert all({a, b} == {"fsrs", "sm2"} for a, b in zip(arms[::2], arms[1::2], strict=True))


def test_editing(client):
    detail = finish(client, question(2, type="cloze", prompt="no gap"))
    [draft] = detail["drafts"]
    url = f"/api/drafts/{draft['id']}"
    assert client.post(f"{url}/approve").json()["detail"]["code"] == "draft_has_problem"
    fields = ("prompt", "answer", "choices", "accepted_answers", "explanation")
    content = {k: draft[k] for k in fields}
    assert client.put(url, json=content).json()["edited"] is False
    edited = client.put(url, json=content | {"prompt": "[...] opens"}).json()
    assert (edited["prompt"], edited["problem"], edited["edited"]) == ("[…] opens", None, True)
    assert client.post(f"{url}/approve").status_code == 200
    assert client.put(url, json=content).json()["detail"]["code"] == "draft_decided"
    assert client.post(f"{url}/reject", json={"reason": "wrong"}).status_code == 409


def test_the_first_wording_survives_edits(client):
    detail = finish(client, question(2, prompt=" Why? \n", answer="Sodium "))
    [draft] = detail["drafts"]
    url = f"/api/drafts/{draft['id']}"
    fields = ("prompt", "answer", "choices", "accepted_answers", "explanation")
    content = {k: draft[k] for k in fields}
    assert client.put(url, json=content).json()["edited"] is False
    client.put(url, json=content | {"prompt": "Why first?"})
    client.put(url, json=content | {"prompt": "Why so?", "answer": "Na"})
    with session_factory()() as session:
        stored = session.get(ItemDraft, draft["id"])
        assert (stored.prompt, stored.answer) == ("Why so?", "Na")
        assert stored.original == content


def test_judgements_report(client, capsys):
    judgements.main()
    assert json.loads(capsys.readouterr().out)["questions"] == []
    detail = finish(
        client,
        question(1, prompt="بله؟"),
        question(2, prompt="b"),
        question(2, prompt="c"),
        question(2, prompt="d", quote="an invented sentence"),
        question(3, prompt="e"),
    )
    ids = [d["id"] for d in detail["drafts"]]
    content = {"prompt": "B", "answer": "x", "choices": [], "accepted_answers": []}
    client.post(f"/api/drafts/{ids[0]}/approve")
    client.put(f"/api/drafts/{ids[1]}", json=content | {"explanation": ""})
    client.post(f"/api/drafts/{ids[1]}/approve")
    client.post(f"/api/drafts/{ids[2]}/reject", json={"reason": "unclear"})
    client.post(f"/api/jobs/{detail['job']['id']}/approve-found")
    judgements.main()
    output = capsys.readouterr().out
    assert output.isascii()
    report = json.loads(output)
    assert [
        (q["prompt"], q["status"], q["judged_individually"], q["rejection_reason"])
        for q in report["questions"]
    ] == [
        ("بله؟", "approved", True, None),
        ("B", "approved", True, None),
        ("c", "rejected", True, "unclear"),
        ("d", "rejected", False, None),
        ("e", "approved", False, None),
    ]
    assert report["questions"][1]["original"]["prompt"] == "b"
    [science] = [q for q in report["quality"] if q["domain"] == "science"]
    assert (science["judged"], science["good"]) == (3, 1)


def test_unreadable_reply_can_be_pasted_again(client):
    job = start(client).json()
    url = f"/api/jobs/{job['id']}/reply"
    for bad in ("sorry, I cannot", '{"questions": [', reply()):
        assert client.post(url, json={"text": bad}).json()["detail"]["code"] == "unreadable_reply"
    good = f"Here you go:\n```json\n{reply(question(2))}\n```\nDone!"
    assert client.post(url, json={"text": good}).json()["status"] == "done"
    assert client.post(url, json={"text": good}).json()["detail"]["code"] == "job_not_waiting"


def test_malformed_entries_are_counted_not_fatal():
    broken = question(2)
    del broken["answer"]
    parsed = parse_reply(reply(question(1), broken, question(2, prompt="a\x00b"), "text"))
    assert (len(parsed.questions), parsed.malformed) == (1, 3)
    with pytest.raises(UnreadableReply):
        parse_reply("[" * 100_000 + "{" * 100_000 + "}")


def test_concepts_are_reused_and_never_form_a_cycle(client):
    document = add(client).json()["id"]
    finish(client, question(2), document=document)
    job = start(client, document=document).json()
    assert "- Action potential" in client.get(f"/api/jobs/{job['id']}/request").text
    concepts = [
        {"name": "NEURON", "description": "", "prerequisites": ["Action potential", "Neuron"]},
        {"name": "Synapse", "description": "", "prerequisites": ["Neuron", "unknown"]},
    ]
    text = reply(question(3, concept="Synapse"), concepts=concepts)
    client.post(f"/api/jobs/{job['id']}/reply", json={"text": text})
    with session_factory()() as session:
        names = {c.id: c.name for c in session.scalars(select(Concept))}
        edges = {
            (names[e.prerequisite_id], names[e.concept_id])
            for e in session.scalars(select(ConceptEdge))
        }
    assert sorted(names.values()) == ["Action potential", "Neuron", "Synapse"]
    assert edges == {("Neuron", "Action potential"), ("Neuron", "Synapse")}
    [edge] = client.get(f"/api/jobs/{job['id']}").json()["edges"]
    url = f"/api/concept-edges/{edge['prerequisite_id']}/{edge['concept_id']}"
    assert client.delete(url).status_code == 204
    assert client.get(f"/api/jobs/{job['id']}").json()["edges"] == []


@pytest.mark.parametrize(
    "options", [{"first": 0}, {"first": 3, "last": 2}, {"last": 4}, {"count": 0}, {"count": 101}]
)
def test_bad_ranges(client, options):
    assert start(client, **options).json()["detail"]["code"] == "bad_range"


def test_api_job(client, use_model):
    model = use_model(reply(question(1), question(2)))
    job = start(client, mode="api", first=1, last=2).json()
    assert job["status"] == "running"
    detail = client.get(f"/api/jobs/{job['id']}").json()
    assert (detail["job"]["status"], detail["job"]["cost_usd"]) == ("done", 0.5)
    assert len(detail["drafts"]) == 2
    [(request, pdf)] = model.calls
    assert pdf.startswith(b"%PDF") and request.material is None


@pytest.mark.parametrize(
    ("result", "code", "cost"),
    [
        (GenerationFailed("llm_refused"), "llm_refused", None),
        ("not json", "llm_bad_reply", 0.5),
        (reply(), "llm_no_questions", 0.5),
        (RuntimeError("bug"), "unexpected", None),
    ],
)
def test_failed_api_job_leaves_no_drafts_but_keeps_its_cost(client, use_model, result, code, cost):
    use_model(result)
    job = start(client, mode="api").json()
    detail = client.get(f"/api/jobs/{job['id']}").json()
    assert (detail["job"]["status"], detail["job"]["error"]) == ("failed", code)
    assert detail["job"]["cost_usd"] == cost
    assert detail["drafts"] == []


def test_running_job_blocks_a_second_and_is_failed_on_restart(client, use_model):
    use_model(reply(question(1)))
    document = add(client).json()["id"]
    job = start(client, mode="api", document=document).json()
    with session_factory().begin() as session:
        session.get(GenerationJob, job["id"]).status = "running"
    again = start(client, mode="api", document=document)
    assert again.json()["detail"]["code"] == "job_running"
    fail_interrupted_jobs()
    assert client.get(f"/api/jobs/{job['id']}").json()["job"]["error"] == "interrupted"


def test_without_a_key_only_manual_mode_works(client, use_model):
    model = use_model("")
    model.is_available = lambda: False
    assert client.get("/api/generation/options").json()["api_available"] is False
    assert start(client, mode="api").json()["detail"]["code"] == "no_api_key"
    assert start(client, mode="manual").status_code == 200


def test_estimate(client, use_model):
    use_model("")
    document = add(client).json()["id"]
    url, body = f"/api/documents/{document}/estimate", {"first_page": 1, "last_page": 2}
    assert client.post(url, json=body | {"question_count": 5}).json()["input_tokens"] == 123
    assert client.post(url, json=body | {"last_page": 9, "question_count": 5}).status_code == 422


def test_quality_counts_only_individual_judgements(client, monkeypatch):
    monkeypatch.setattr(drafts, "MIN_JUDGED", 4)
    detail = finish(client, *(question(2, prompt=f"q{i}") for i in range(8)))
    ids = [d["id"] for d in detail["drafts"]]

    def science():
        return next(
            q for q in client.get("/api/generation/quality").json() if q["domain"] == "science"
        )

    assert science() | {"judged": 0, "low": None, "experimental": True} == science()
    for draft_id in ids[:4]:
        client.post(f"/api/drafts/{draft_id}/approve")
    assert (science()["good"], science()["experimental"]) == (4, False)
    content = {"prompt": "x", "answer": "y", "choices": [], "accepted_answers": []}
    client.put(f"/api/drafts/{ids[4]}", json=content | {"explanation": ""})
    client.post(f"/api/drafts/{ids[4]}/approve")
    client.post(f"/api/drafts/{ids[5]}/reject", json={"reason": "wrong"})
    client.post(f"/api/jobs/{detail['job']['id']}/approve-found")
    result = science()
    assert (result["judged"], result["good"], result["edited"], result["rejected"]) == (6, 4, 1, 1)
    assert result["experimental"] is True


def test_every_domain_has_a_pack():
    assert len({pack.version for pack in PACKS.values()}) == len(PACKS) == 4


def test_failed_commit_is_reported_to_the_client(client):
    """The transaction ends before the response is sent, not after."""

    def fail(session):
        raise RuntimeError("disk full")

    event.listen(Session, "before_commit", fail)
    try:
        with pytest.raises(RuntimeError, match="disk full"):
            add(client)
    finally:
        event.remove(Session, "before_commit", fail)
    assert client.get("/api/documents").json() == []


def test_phase_one_data_survives_the_migrations(migrated, alembic_config):
    from alembic import command

    command.downgrade(alembic_config, "0001")
    try:
        with session_factory().begin() as session:
            session.execute(
                text("""
                TRUNCATE users CASCADE;
                INSERT INTO users (id, name) OVERRIDING SYSTEM VALUE VALUES (900, 'old');
                INSERT INTO decks (id, user_id, name, domain) OVERRIDING SYSTEM VALUE
                    VALUES (900, 900, 'd', 'science');
                INSERT INTO items (id, deck_id, question_type, prompt, answer, content_hash)
                    OVERRIDING SYSTEM VALUE VALUES (900, 900, 'recall', 'q', 'a', 'h');
                INSERT INTO review_events (client_event_id, user_id, item_id, shown_at,
                    reviewed_at, duration_ms, grade, is_correct, question_type, scheduler,
                    scheduler_version, policy, policy_version, propensity, next_due_at)
                    VALUES (gen_random_uuid(), 900, 900, now(), now(), 5, 3, true, 'recall',
                    'fsrs', '1', 'p', '1', 1, now());
                """)
            )
    finally:
        command.upgrade(alembic_config, "head")
    with session_factory().begin() as session:
        item = session.get(Item, 900)
        assert (item.prompt, item.accepted_answers, item.choices) == ("q", [], None)
        assert session.scalar(text("SELECT count(*) FROM review_events WHERE grade = 3")) == 1
        assert session.scalars(select(ItemDraft)).all() == []
        session.execute(text("TRUNCATE users CASCADE"))
