"""Deciding which generated questions become items."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ale.content.importers import ParsedItem
from ale.content.packs import PACKS
from ale.content.verify import Verification, find_problem, normalise_blank
from ale.db.models import (
    Concept,
    ConceptEdge,
    Deck,
    Document,
    Domain,
    DraftStatus,
    GenerationJob,
    ItemConcept,
    ItemDraft,
)
from ale.engine.questions import QuestionType
from ale.services.generation import JobNotFound, get_job
from ale.services.library import import_items
from ale.services.progress import wilson_interval

# A subject stays "experimental" until enough of its questions have been judged and
# enough of those were good as they came.
MIN_JUDGED = 50
MIN_GOOD_SHARE = 0.9


class RejectionReason(StrEnum):
    WRONG = "wrong"
    NOT_IN_SOURCE = "not_in_source"
    UNCLEAR = "unclear"
    USELESS = "useless"


class DraftNotFound(Exception):
    pass


class DraftDecided(Exception):
    """The draft is already an item."""


class DraftHasProblem(Exception):
    """The question cannot work as it is and must be edited first."""


@dataclass(frozen=True)
class DraftContent:
    prompt: str
    answer: str
    choices: list[str]
    accepted_answers: list[str]
    explanation: str


@dataclass(frozen=True)
class Edge:
    prerequisite_id: int
    prerequisite: str
    concept_id: int
    concept: str


@dataclass(frozen=True)
class Quality:
    """How often questions were good as they came, among those judged one by one."""

    domain: str
    judged: int
    good: int
    edited: int
    rejected: int
    low: float | None
    high: float | None
    experimental: bool


def list_drafts(session: Session, job: GenerationJob) -> list[tuple[ItemDraft, str | None]]:
    """Drafts with the name of their concept, in the order the model wrote them."""
    return [
        (draft, name)
        for draft, name in session.execute(
            select(ItemDraft, Concept.name)
            .outerjoin(Concept, Concept.id == ItemDraft.concept_id)
            .where(ItemDraft.job_id == job.id)
            .order_by(ItemDraft.id)
        )
    ]


def count_pending(session: Session, document_id: int) -> dict[int, int]:
    """Drafts waiting for a decision, by job. Jobs without any are left out."""
    rows = session.execute(
        select(ItemDraft.job_id, func.count())
        .join(GenerationJob, GenerationJob.id == ItemDraft.job_id)
        .where(GenerationJob.document_id == document_id, ItemDraft.status == DraftStatus.PENDING)
        .group_by(ItemDraft.job_id)
    )
    return dict(rows.all())


def edit_draft(session: Session, user_id: int, draft_id: int, content: DraftContent) -> ItemDraft:
    draft = _lock_draft(session, user_id, draft_id)
    if draft.status == DraftStatus.APPROVED:
        raise DraftDecided
    question_type = QuestionType(draft.question_type)
    prompt = content.prompt.strip()
    if question_type is QuestionType.CLOZE:
        prompt = normalise_blank(prompt)
    new = {
        "prompt": prompt,
        "answer": content.answer.strip(),
        "choices": content.choices if question_type is QuestionType.MULTIPLE_CHOICE else [],
        "accepted_answers": [a.strip() for a in content.accepted_answers if a.strip()],
        "explanation": content.explanation.strip(),
    }
    # Saving without a change must not count against the quality of the question.
    if any(getattr(draft, name) != value for name, value in new.items()):
        draft.edited = True
        for name, value in new.items():
            setattr(draft, name, value)
    job = get_job(session, user_id, draft.job_id)
    allowed = PACKS[Domain(job.document.deck.domain)].types
    draft.problem = find_problem(question_type, allowed, draft.prompt, draft.answer, draft.choices)
    session.flush()
    return draft


def approve_draft(
    session: Session, user_id: int, draft_id: int, now: datetime, *, experiment_enabled: bool
) -> ItemDraft:
    draft = _lock_draft(session, user_id, draft_id)
    if draft.status == DraftStatus.APPROVED:
        return draft
    if draft.problem is not None:
        raise DraftHasProblem
    draft.judged_at = now
    _make_items(session, user_id, draft.job_id, [draft], experiment_enabled)
    return draft


def approve_all_found(
    session: Session, user_id: int, job_id: int, *, experiment_enabled: bool
) -> int:
    """Approve every pending draft whose quote was found. Returns how many."""
    job = get_job(session, user_id, job_id)
    drafts = session.scalars(
        select(ItemDraft)
        .where(
            ItemDraft.job_id == job.id,
            ItemDraft.status == DraftStatus.PENDING,
            ItemDraft.verification == Verification.FOUND,
            ItemDraft.problem.is_(None),
        )
        .order_by(ItemDraft.id)
        .with_for_update()
    ).all()
    _make_items(session, user_id, job.id, list(drafts), experiment_enabled)
    return len(drafts)


def reject_draft(
    session: Session, user_id: int, draft_id: int, reason: RejectionReason, now: datetime
) -> ItemDraft:
    draft = _lock_draft(session, user_id, draft_id)
    if draft.status == DraftStatus.APPROVED:
        raise DraftDecided
    draft.status, draft.rejection_reason, draft.judged_at = DraftStatus.REJECTED, reason, now
    session.flush()
    return draft


def list_edges(session: Session, job: GenerationJob) -> list[Edge]:
    """Prerequisites of the concepts this job's questions are about."""
    before, after = Concept.__table__.alias(), Concept.__table__.alias()
    asked = select(ItemDraft.concept_id).where(
        ItemDraft.job_id == job.id, ItemDraft.concept_id.is_not(None)
    )
    rows = session.execute(
        select(before.c.id, before.c.name, after.c.id, after.c.name)
        .select_from(ConceptEdge)
        .join(before, before.c.id == ConceptEdge.prerequisite_id)
        .join(after, after.c.id == ConceptEdge.concept_id)
        .where(ConceptEdge.concept_id.in_(asked))
        .order_by(after.c.id, before.c.id)
    )
    return [Edge(*row) for row in rows]


def delete_edge(session: Session, user_id: int, prerequisite_id: int, concept_id: int) -> None:
    own = (
        select(Concept.id)
        .join(Deck, Deck.id == Concept.deck_id)
        .where(Deck.user_id == user_id)
        .scalar_subquery()
    )
    session.execute(
        delete(ConceptEdge).where(
            ConceptEdge.prerequisite_id == prerequisite_id,
            ConceptEdge.concept_id == concept_id,
            ConceptEdge.concept_id.in_(own),
        )
    )


def get_quality(session: Session, user_id: int) -> list[Quality]:
    """One entry per subject. Only the current version of its pack counts."""
    approved = ItemDraft.status == DraftStatus.APPROVED
    versions = {pack.version: domain for domain, pack in PACKS.items()}
    rows = session.execute(
        select(
            GenerationJob.pack_version,
            func.count(),
            func.count(case((approved & ~ItemDraft.edited, 1))),
            func.count(case((approved & ItemDraft.edited, 1))),
        )
        .select_from(ItemDraft)
        .join(GenerationJob, GenerationJob.id == ItemDraft.job_id)
        .join(Document, Document.id == GenerationJob.document_id)
        .join(Deck, Deck.id == Document.deck_id)
        .where(
            Deck.user_id == user_id,
            ItemDraft.judged_at.is_not(None),
            GenerationJob.pack_version.in_(versions),
        )
        .group_by(GenerationJob.pack_version)
    )
    counts = {versions[version]: (judged, good, edited) for version, judged, good, edited in rows}
    result = []
    for domain in Domain:
        judged, good, edited = counts.get(domain, (0, 0, 0))
        low, high = wilson_interval(good, judged) if judged else (None, None)
        result.append(
            Quality(
                domain=domain,
                judged=judged,
                good=good,
                edited=edited,
                rejected=judged - good - edited,
                low=low,
                high=high,
                experimental=judged < MIN_JUDGED or good / judged < MIN_GOOD_SHARE,
            )
        )
    return result


def _lock_draft(session: Session, user_id: int, draft_id: int) -> ItemDraft:
    draft = session.scalars(
        select(ItemDraft).where(ItemDraft.id == draft_id).with_for_update()
    ).one_or_none()
    if draft is None:
        raise DraftNotFound
    try:
        get_job(session, user_id, draft.job_id)
    except JobNotFound:
        raise DraftNotFound from None
    return draft


def _make_items(
    session: Session,
    user_id: int,
    job_id: int,
    drafts: list[ItemDraft],
    experiment_enabled: bool,
) -> None:
    if not drafts:
        return
    document = get_job(session, user_id, job_id).document
    result = import_items(
        session,
        user_id,
        document.deck.name,
        Domain(document.deck.domain),
        [
            ParsedItem(
                prompt=draft.prompt,
                answer=draft.answer,
                question_type=QuestionType(draft.question_type),
                choices=tuple(draft.choices),
                accepted_answers=tuple(draft.accepted_answers),
                explanation=draft.explanation or None,
                document_id=document.id,
                source_page=draft.source_page,
                source_quote=draft.source_quote,
            )
            for draft in drafts
        ],
        experiment_enabled=experiment_enabled,
    )
    for draft, item_id in zip(drafts, result.item_ids, strict=True):
        draft.status, draft.rejection_reason = DraftStatus.APPROVED, None
        draft.item_id = item_id
        if draft.concept_id is not None:
            session.execute(
                insert(ItemConcept)
                .values(item_id=item_id, concept_id=draft.concept_id)
                .on_conflict_do_nothing()
            )
    session.flush()
