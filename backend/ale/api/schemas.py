import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ale.engine.memory import Grade
from ale.services.reviews import Reason

TypedAnswer = Annotated[str, StringConstraints(max_length=5_000, pattern=r"^[^\x00]*$")]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class DeckOut(Out):
    id: int
    name: str
    domain: str
    items: int
    started: int
    due: int


class SkippedOut(Out):
    line: int
    reason: str


class ImportOut(BaseModel):
    deck_id: int
    deck_name: str
    imported: int
    duplicates: int
    skipped: list[SkippedOut]


class DocumentOut(Out):
    id: int
    deck_id: int
    deck_name: str
    domain: str
    filename: str
    kind: str
    pages: int
    pages_without_text: int


class ItemOut(Out):
    id: int
    deck_name: str
    domain: str
    question_type: str
    prompt: str
    answer: str
    choices: list[str] | None
    explanation: str | None
    document_id: int | None
    source_page: int | None
    source_quote: str | None


class QueueOut(BaseModel):
    """What to study now.

    Neither the scheduler nor its prediction is included: seeing them before
    grading would bias the grade, which is the data everything else rests on.
    """

    item: ItemOut | None
    reason: Reason | None
    due: int
    new_left_today: int
    reviewed_today: int
    next_due_at: datetime | None


class ReviewIn(BaseModel):
    client_event_id: uuid.UUID
    grade: Grade
    duration_ms: int = Field(ge=0, le=3_600_000)
    typed_answer: TypedAnswer | None = None


class CheckIn(BaseModel):
    typed_answer: TypedAnswer


class CheckOut(BaseModel):
    correct: bool | None


class ReviewOut(Out):
    """No prediction here either: only FSRS items have one, so it would unblind the item."""

    reviewed_at: datetime
    next_due_at: datetime


class DayCountOut(Out):
    day: date
    count: int
    correct: int | None


class CalibrationOut(Out):
    reviews: int
    required: int
    predicted: float | None
    actual: float | None
    actual_low: float | None
    actual_high: float | None


class ProgressOut(Out):
    items: int
    started: int
    reviews: int
    history: list[DayCountOut]
    forecast: list[DayCountOut]
    calibration: CalibrationOut
    experiment_items: dict[str, int]
    probes_answered: int
