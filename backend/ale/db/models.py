"""Database schema.

`review_events` is the source of truth and is never updated (a trigger enforces
it). `memory_states` is a cache that `services.reviews.rebuild_memory_states` can
recreate from the events.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    LargeBinary,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_N_label)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {  # noqa: RUF012
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[str]: JSONB,
    }


class Domain(StrEnum):
    LANGUAGE = "language"
    SCIENCE = "science"
    PROGRAMMING = "programming"
    MATH = "math"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Deck(Base):
    __tablename__ = "decks"
    __table_args__ = (UniqueConstraint("user_id", "name"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("deck_id", "content_hash"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    deck_id: Mapped[int] = mapped_column(ForeignKey("decks.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(16))
    # Loaded only when asked for: lists of documents must not read every file.
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    deck: Mapped[Deck] = relationship()


class DocumentPage(Base):
    __tablename__ = "document_pages"

    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )
    number: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    text: Mapped[str] = mapped_column(Text)
    # False for a scanned page, whose quotes cannot be checked automatically.
    has_text: Mapped[bool]


class Item(Base):
    __tablename__ = "items"
    __table_args__ = (UniqueConstraint("deck_id", "content_hash"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    deck_id: Mapped[int] = mapped_column(ForeignKey("decks.id", ondelete="CASCADE"))
    question_type: Mapped[str] = mapped_column(String(32))
    prompt: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    # Only for multiple choice; includes the answer.
    choices: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    # Other answers that are also right, for automatic checking.
    accepted_answers: Mapped[list[str]] = mapped_column(server_default="[]", default=list)
    explanation: Mapped[str | None] = mapped_column(Text)
    document_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), index=True
    )
    source_page: Mapped[int | None]
    source_quote: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    deck: Mapped[Deck] = relationship()
    assignment: Mapped["ExperimentAssignment"] = relationship(cascade="all, delete-orphan")


class ExperimentAssignment(Base):
    """Which scheduler an item uses, and with what probability it was chosen."""

    __tablename__ = "experiment_assignments"

    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), primary_key=True
    )
    scheduler: Mapped[str] = mapped_column(String(32))
    propensity: Mapped[float]
    assigned_at: Mapped[datetime] = mapped_column(server_default=func.now())


class MemoryState(Base):
    """Derived from `review_events`. An item without a row has never been reviewed."""

    __tablename__ = "memory_states"

    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), primary_key=True
    )
    state: Mapped[dict[str, Any]]
    due_at: Mapped[datetime] = mapped_column(index=True)
    last_reviewed_at: Mapped[datetime]


class Concept(Base):
    __tablename__ = "concepts"
    __table_args__ = (UniqueConstraint("deck_id", "name_key"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    deck_id: Mapped[int] = mapped_column(ForeignKey("decks.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    name_key: Mapped[str] = mapped_column(String(400))  # the name, normalised for comparison
    description: Mapped[str] = mapped_column(Text)


class ConceptEdge(Base):
    """`prerequisite` should be understood before `concept`. The graph has no cycles."""

    __tablename__ = "concept_edges"

    prerequisite_id: Mapped[int] = mapped_column(
        ForeignKey("concepts.id", ondelete="CASCADE"), primary_key=True
    )
    concept_id: Mapped[int] = mapped_column(
        ForeignKey("concepts.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class ItemConcept(Base):
    __tablename__ = "item_concepts"

    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), primary_key=True
    )
    concept_id: Mapped[int] = mapped_column(
        ForeignKey("concepts.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class JobMode(StrEnum):
    MANUAL = "manual"  # the user carries the request to a chat and the reply back
    API = "api"


class JobStatus(StrEnum):
    WAITING = "waiting"  # for a pasted reply
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class GenerationJob(Base):
    """One request for questions about one range of pages."""

    __tablename__ = "generation_jobs"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    first_page: Mapped[int]
    last_page: Mapped[int]
    question_count: Mapped[int]
    mode: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(String(64))
    pack_version: Mapped[str] = mapped_column(String(64))
    # Frozen when the job is created, so that a reply always belongs to a known request.
    existing_concepts: Mapped[list[str]]
    model: Mapped[str | None] = mapped_column(String(100))
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    cost_usd: Mapped[float | None]
    malformed: Mapped[int] = mapped_column(server_default="0", default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]

    document: Mapped[Document] = relationship()


class DraftStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ItemDraft(Base):
    """A generated question. It becomes an item only when a person approves it."""

    __tablename__ = "item_drafts"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("generation_jobs.id", ondelete="CASCADE"), index=True
    )
    concept_id: Mapped[int | None] = mapped_column(ForeignKey("concepts.id", ondelete="SET NULL"))
    question_type: Mapped[str] = mapped_column(String(32))
    prompt: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    choices: Mapped[list[str]]
    accepted_answers: Mapped[list[str]]
    explanation: Mapped[str] = mapped_column(Text)
    source_page: Mapped[int]
    source_quote: Mapped[str] = mapped_column(Text)

    verification: Mapped[str] = mapped_column(String(16))
    problem: Mapped[str | None] = mapped_column(String(32))  # why it cannot work as it is

    status: Mapped[str] = mapped_column(String(16))
    rejection_reason: Mapped[str | None] = mapped_column(String(32))
    edited: Mapped[bool] = mapped_column(server_default="false", default=False)
    # The fields as the model wrote them, kept when they are first edited.
    original: Mapped[dict[str, Any] | None]
    # Set when a person decided about this one question. Approving many at once and
    # automatic rejections leave it empty: they say nothing about quality.
    judged_at: Mapped[datetime | None]
    item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id", ondelete="SET NULL"))


class RetentionProbe(Base):
    """One recall test per experiment item, about 30 days after it was first studied.

    This is the experiment's outcome. It is kept out of `review_events` because the
    schedulers must not learn from it: that would make the test part of the treatment.
    """

    __tablename__ = "retention_probes"
    __table_args__ = (CheckConstraint("grade BETWEEN 1 AND 4", name="grade_range"),)

    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), primary_key=True
    )
    client_event_id: Mapped[uuid.UUID]
    shown_at: Mapped[datetime]
    answered_at: Mapped[datetime]
    duration_ms: Mapped[int]
    grade: Mapped[int]
    is_correct: Mapped[bool]
    first_reviewed_at: Mapped[datetime]
    last_reviewed_at: Mapped[datetime]


class ReviewEvent(Base):
    __tablename__ = "review_events"
    __table_args__ = (
        UniqueConstraint("user_id", "client_event_id"),
        CheckConstraint("grade BETWEEN 1 AND 4", name="grade_range"),
        CheckConstraint("propensity > 0 AND propensity <= 1", name="propensity_range"),
        CheckConstraint("predicted_p BETWEEN 0 AND 1", name="predicted_p_range"),
        Index(None, "user_id", "reviewed_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    client_event_id: Mapped[uuid.UUID]
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), index=True)

    shown_at: Mapped[datetime]
    reviewed_at: Mapped[datetime]
    duration_ms: Mapped[int]
    grade: Mapped[int]
    is_correct: Mapped[bool]
    question_type: Mapped[str] = mapped_column(String(32))
    typed_answer: Mapped[str | None] = mapped_column(Text)
    # None when nothing was typed or the answer cannot be checked automatically. The
    # grade is the learner's own and may disagree.
    auto_correct: Mapped[bool | None]

    # What the system believed and decided at the time. None of this can be
    # reconstructed later, so it is stored with every answer.
    elapsed_days: Mapped[float | None]  # None on the first review
    predicted_p: Mapped[float | None]  # None when the scheduler gives no probability
    scheduler: Mapped[str] = mapped_column(String(32))
    scheduler_version: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(64))
    policy_version: Mapped[str] = mapped_column(String(64))
    propensity: Mapped[float]
    next_due_at: Mapped[datetime]
