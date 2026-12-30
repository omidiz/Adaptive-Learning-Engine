"""Jobs that turn a range of pages into question drafts."""

import logging
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ale.content.documents import DocumentKind, slice_pdf
from ale.content.generate import (
    MAX_PAGES_PER_JOB,
    MAX_QUESTIONS_PER_JOB,
    GeneratedConcept,
    ParsedReply,
    Request,
    UnreadableReply,
    build_request,
    parse_reply,
)
from ale.content.llm import Estimate, GenerationFailed, LanguageModel, Reply
from ale.content.packs import PACKS
from ale.content.verify import (
    Verification,
    check_quotes,
    closes_cycle,
    find_problem,
    normalise_blank,
)
from ale.db.models import (
    Concept,
    ConceptEdge,
    Deck,
    Document,
    DocumentPage,
    Domain,
    DraftStatus,
    GenerationJob,
    ItemDraft,
    JobMode,
    JobStatus,
)
from ale.db.session import session_factory
from ale.engine.questions import QuestionType
from ale.services.documents import get_document
from ale.text import words

log = logging.getLogger(__name__)


class JobNotFound(Exception):
    pass


class JobNotWaiting(Exception):
    """The job already has its reply."""


class JobRunning(Exception):
    """Another job of the same document is running; a second one would be paid twice."""


class BadRange(Exception):
    pass


def create_job(
    session: Session,
    user_id: int,
    document_id: int,
    first_page: int,
    last_page: int,
    question_count: int,
    mode: JobMode,
) -> GenerationJob:
    document = get_document(session, user_id, document_id)
    # Two clicks must not start two paid requests.
    session.execute(select(Document.id).where(Document.id == document.id).with_for_update())
    check_range(session, document, first_page, last_page)
    if not 1 <= question_count <= MAX_QUESTIONS_PER_JOB:
        raise BadRange
    running = select(GenerationJob.id).where(
        GenerationJob.document_id == document.id, GenerationJob.status == JobStatus.RUNNING
    )
    if mode is JobMode.API and session.scalar(running.limit(1)):
        raise JobRunning
    job = GenerationJob(
        document=document,
        first_page=first_page,
        last_page=last_page,
        question_count=question_count,
        mode=mode,
        status=JobStatus.RUNNING if mode is JobMode.API else JobStatus.WAITING,
        pack_version=PACKS[Domain(document.deck.domain)].version,
        existing_concepts=_concept_names(session, document.deck_id),
        malformed=0,
    )
    session.add(job)
    session.flush()
    return job


def check_range(session: Session, document: Document, first_page: int, last_page: int) -> None:
    last_existing = session.scalars(
        select(DocumentPage.number)
        .where(DocumentPage.document_id == document.id)
        .order_by(DocumentPage.number.desc())
        .limit(1)
    ).one()
    if not 1 <= first_page <= last_page <= last_existing:
        raise BadRange
    if last_page - first_page + 1 > MAX_PAGES_PER_JOB:
        raise BadRange


def get_job(session: Session, user_id: int, job_id: int) -> GenerationJob:
    job = session.scalars(
        select(GenerationJob)
        .join(Document, Document.id == GenerationJob.document_id)
        .join(Deck, Deck.id == Document.deck_id)
        .where(GenerationJob.id == job_id, Deck.user_id == user_id)
    ).one_or_none()
    if job is None:
        raise JobNotFound
    return job


def list_jobs(session: Session, user_id: int, document_id: int) -> list[GenerationJob]:
    document = get_document(session, user_id, document_id)
    return list(
        session.scalars(
            select(GenerationJob)
            .where(GenerationJob.document_id == document.id)
            .order_by(GenerationJob.id.desc())
        )
    )


def job_request(session: Session, job: GenerationJob) -> Request:
    return _request(
        session,
        job.document,
        job.first_page,
        job.last_page,
        job.question_count,
        job.existing_concepts,
    )


def job_pdf(job: GenerationJob) -> bytes | None:
    """The pages of the job as a PDF, or None for documents that are sent as text."""
    if job.document.kind != DocumentKind.PDF:
        return None
    return slice_pdf(job.document.content, job.first_page, job.last_page)


def estimate(
    session: Session,
    user_id: int,
    model: LanguageModel,
    document_id: int,
    first_page: int,
    last_page: int,
    question_count: int,
) -> Estimate:
    document = get_document(session, user_id, document_id)
    check_range(session, document, first_page, last_page)
    request = _request(
        session,
        document,
        first_page,
        last_page,
        question_count,
        _concept_names(session, document.deck_id),
    )
    pdf = None
    if document.kind == DocumentKind.PDF:
        pdf = slice_pdf(document.content, first_page, last_page)
    return model.estimate(request, pdf, question_count)


def submit_pasted_reply(session: Session, user_id: int, job_id: int, text: str) -> GenerationJob:
    """Finish a manual job. An unreadable reply leaves it waiting, to be pasted again."""
    job = get_job(session, user_id, job_id)
    session.refresh(job, with_for_update=True)
    if job.status != JobStatus.WAITING:
        raise JobNotWaiting
    reply = parse_reply(text)
    if not reply.questions:
        raise UnreadableReply
    _store_reply(session, job, reply)
    return job


def run_api_job(job_id: int, model: LanguageModel) -> None:
    """Run one job in the background. Every outcome is stored on the job."""
    sessions = session_factory()
    try:
        with sessions() as session:
            job = session.get_one(GenerationJob, job_id)
            request, pdf = job_request(session, job), job_pdf(job)
        # No transaction stays open while the model writes, which takes minutes.
        reply = model.generate(request, pdf)
        with sessions.begin() as session:
            job = session.get(GenerationJob, job_id)
            if job is None:  # the document was deleted meanwhile
                return
            _record_usage(job, reply)
        parsed = parse_reply(reply.text)
        if not parsed.questions:
            raise GenerationFailed("llm_no_questions")
        with sessions.begin() as session:
            if job := session.get(GenerationJob, job_id):
                _store_reply(session, job, parsed)
    except GenerationFailed as error:
        _fail(job_id, error.code)
    except UnreadableReply:
        _fail(job_id, "llm_bad_reply")
    except Exception:
        log.exception("Generation job %s failed", job_id)
        _fail(job_id, "unexpected")


def fail_interrupted_jobs() -> None:
    """Called at startup: nothing can still be running then.

    They are not restarted, because the model may already have been paid for its work.
    """
    with session_factory().begin() as session:
        session.execute(
            update(GenerationJob)
            .where(GenerationJob.status == JobStatus.RUNNING)
            .values(status=JobStatus.FAILED, error="interrupted", finished_at=datetime.now(UTC))
        )


def _fail(job_id: int, code: str) -> None:
    with session_factory().begin() as session:
        if job := session.get(GenerationJob, job_id):
            job.status, job.error, job.finished_at = JobStatus.FAILED, code, datetime.now(UTC)


def _record_usage(job: GenerationJob, reply: Reply) -> None:
    job.model = reply.model
    job.input_tokens = reply.input_tokens
    job.output_tokens = reply.output_tokens
    job.cost_usd = reply.cost_usd


def _request(
    session: Session,
    document: Document,
    first_page: int,
    last_page: int,
    question_count: int,
    existing_concepts: list[str],
) -> Request:
    pages = None
    if document.kind != DocumentKind.PDF:
        pages = list(_page_texts(session, document.id, first_page, last_page).values())
    pack = PACKS[Domain(document.deck.domain)]
    return build_request(pack, pages, question_count, existing_concepts)


def _page_texts(session: Session, document_id: int, first: int, last: int) -> dict[int, str]:
    rows = session.execute(
        select(DocumentPage.number, DocumentPage.text)
        .where(DocumentPage.document_id == document_id, DocumentPage.number.between(first, last))
        .order_by(DocumentPage.number)
    )
    return dict(rows.all())


def _concept_names(session: Session, deck_id: int) -> list[str]:
    return list(
        session.scalars(select(Concept.name).where(Concept.deck_id == deck_id).order_by(Concept.id))
    )


def _store_reply(session: Session, job: GenerationJob, reply: ParsedReply) -> None:
    concepts = _store_concepts(session, job.document.deck_id, reply.concepts)
    allowed = PACKS[Domain(job.document.deck.domain)].types
    pages = _page_texts(session, job.document_id, job.first_page, job.last_page)
    # The model counts pages from the start of what it was given.
    offset = job.first_page - 1
    checks = check_quotes([(q.page + offset, q.quote) for q in reply.questions], pages)

    for question, check in zip(reply.questions, checks, strict=True):
        is_cloze = question.type is QuestionType.CLOZE
        prompt = normalise_blank(question.prompt) if is_cloze else question.prompt
        prompt, answer = prompt.strip(), question.answer.strip()
        is_choice = question.type is QuestionType.MULTIPLE_CHOICE
        choices = [choice.strip() for choice in question.choices] if is_choice else []
        problem = find_problem(question.type, allowed, prompt, answer, choices)
        rejected = problem is not None or check.verification is Verification.NOT_FOUND
        session.add(
            ItemDraft(
                job_id=job.id,
                concept_id=concepts.get(_concept_key(question.concept)),
                question_type=question.type,
                prompt=prompt,
                answer=answer,
                choices=choices,
                accepted_answers=[a.strip() for a in question.accepted_answers if a.strip()],
                explanation=question.explanation.strip(),
                source_page=check.page,
                source_quote=question.quote,
                verification=check.verification,
                problem=problem,
                status=DraftStatus.REJECTED if rejected else DraftStatus.PENDING,
                edited=False,
            )
        )
    job.malformed = reply.malformed
    job.status, job.finished_at = JobStatus.DONE, datetime.now(UTC)
    session.flush()


def _store_concepts(
    session: Session, deck_id: int, generated: list[GeneratedConcept]
) -> dict[str, int]:
    """Add new concepts and prerequisites. Returns the id of every concept of the deck."""
    # One reply at a time per deck, or two could together build a cycle.
    session.execute(select(Deck.id).where(Deck.id == deck_id).with_for_update())
    known = {
        concept.name_key: concept
        for concept in session.scalars(select(Concept).where(Concept.deck_id == deck_id))
    }
    for entry in generated:
        key = _concept_key(entry.name)
        if key not in known:
            known[key] = Concept(
                deck_id=deck_id,
                name=entry.name.strip(),
                name_key=key,
                description=entry.description,
            )
            session.add(known[key])
    session.flush()
    ids = {key: concept.id for key, concept in known.items()}

    edges = {
        (edge.prerequisite_id, edge.concept_id)
        for edge in session.scalars(
            select(ConceptEdge).where(ConceptEdge.concept_id.in_(ids.values()))
        )
    }
    for entry in generated:
        concept_id = ids[_concept_key(entry.name)]
        for name in entry.prerequisites:
            prerequisite_id = ids.get(_concept_key(name))
            if prerequisite_id is None or (prerequisite_id, concept_id) in edges:
                continue
            if closes_cycle(edges, prerequisite_id, concept_id):
                continue
            edges.add((prerequisite_id, concept_id))
            session.add(ConceptEdge(prerequisite_id=prerequisite_id, concept_id=concept_id))
    session.flush()
    return ids


def _concept_key(name: str) -> str:
    # A name made only of symbols, such as "+=", has no words.
    return (words(name) or name.strip())[:400]
