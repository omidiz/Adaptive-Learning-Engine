from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import StringConstraints
from sqlalchemy import select

from ale.config import get_settings
from ale.content import importers
from ale.content.documents import UnreadableDocument
from ale.content.generate import UnreadableReply
from ale.db.models import Domain
from ale.services import documents, drafts, generation, library, progress, reviews

from .deps import Now, SessionDep, SettingsDep, Timezone, UserId
from .generation import router as generation_router
from .schemas import (
    CheckIn,
    CheckOut,
    DeckOut,
    DocumentOut,
    ImportOut,
    ItemOut,
    ProgressOut,
    QueueOut,
    ReviewIn,
    ReviewOut,
    SkippedOut,
)

MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_DOCUMENT_BYTES = 32 * 1024 * 1024  # also the size limit of an API request with a PDF

DeckName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200), Form()
]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    generation.fail_interrupted_jobs()
    yield


app = FastAPI(title="Adaptive Learning Engine", lifespan=lifespan)
app.include_router(generation_router)


# Raised by services; the transaction is rolled back before the response is sent.
ERRORS: dict[type[Exception], tuple[int, str]] = {
    reviews.ItemNotFound: (404, "item_not_found"),
    reviews.NotDue: (409, "not_due"),
    reviews.EventConflict: (409, "event_conflict"),
    documents.DocumentNotFound: (404, "document_not_found"),
    generation.JobNotFound: (404, "job_not_found"),
    generation.JobNotWaiting: (409, "job_not_waiting"),
    generation.JobRunning: (409, "job_running"),
    generation.BadRange: (422, "bad_range"),
    UnreadableReply: (422, "unreadable_reply"),
    drafts.DraftNotFound: (404, "draft_not_found"),
    drafts.DraftDecided: (409, "draft_decided"),
    drafts.DraftHasProblem: (409, "draft_has_problem"),
}


def _handle_service_error(_: Request, error: Exception) -> JSONResponse:
    status, code = ERRORS[type(error)]
    return JSONResponse({"detail": {"code": code}}, status)


for error_type in ERRORS:
    app.add_exception_handler(error_type, _handle_service_error)


@app.get("/api/health")
def health(session: SessionDep) -> dict[str, str]:
    session.execute(select(1))
    return {"status": "ok"}


@app.get("/api/decks")
def list_decks(session: SessionDep, user_id: UserId, now: Now) -> list[DeckOut]:
    return [DeckOut.model_validate(d) for d in library.list_decks(session, user_id, now)]


@app.post("/api/import")
def import_file(
    session: SessionDep,
    user_id: UserId,
    settings: SettingsDep,
    file: Annotated[UploadFile, File()],
    deck_name: DeckName,
    domain: Annotated[Domain, Form()],
) -> ImportOut:
    data = _read_upload(file, MAX_IMPORT_BYTES)
    try:
        parsed = importers.parse(data)
        if not parsed.items and not parsed.skipped:
            raise importers.ImportFailed("empty")
    except importers.ImportFailed as error:
        raise HTTPException(422, {"code": error.code, "line": error.line}) from None
    if not parsed.items:
        # Nothing usable: report why without creating an empty deck.
        first = parsed.skipped[0]
        raise HTTPException(
            422, {"code": "no_valid_rows", "line": first.line, "reason": first.reason}
        )

    result = library.import_items(
        session,
        user_id,
        deck_name,
        domain,
        parsed.items,
        experiment_enabled=settings.experiment_enabled,
    )
    return ImportOut(
        deck_id=result.deck.id,
        deck_name=result.deck.name,
        imported=result.imported,
        duplicates=result.duplicates,
        skipped=[SkippedOut.model_validate(s) for s in parsed.skipped],
    )


def _read_upload(file: UploadFile, limit: int) -> bytes:
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, {"code": "file_too_large"})
    return data


@app.post("/api/documents")
def add_document(
    session: SessionDep,
    user_id: UserId,
    file: Annotated[UploadFile, File()],
    deck_name: DeckName,
    domain: Annotated[Domain, Form()],
) -> DocumentOut:
    data = _read_upload(file, MAX_DOCUMENT_BYTES)
    try:
        document = documents.add_document(
            session, user_id, deck_name, domain, file.filename or "document", data
        )
    except UnreadableDocument as error:
        raise HTTPException(422, {"code": error.code}) from None
    return DocumentOut.model_validate(document)


@app.get("/api/documents")
def list_documents(session: SessionDep, user_id: UserId) -> list[DocumentOut]:
    return [DocumentOut.model_validate(d) for d in documents.list_documents(session, user_id)]


@app.get("/api/documents/{document_id}")
def get_document(document_id: int, session: SessionDep, user_id: UserId) -> DocumentOut:
    return DocumentOut.model_validate(documents.get_summary(session, user_id, document_id))


@app.delete("/api/documents/{document_id}", status_code=204)
def delete_document(document_id: int, session: SessionDep, user_id: UserId) -> None:
    documents.delete_document(session, user_id, document_id)


@app.get("/api/documents/{document_id}/pages/{number}")
def get_page(document_id: int, number: int, session: SessionDep, user_id: UserId) -> Response:
    """The page as a person sees it: an image for PDFs, text for everything else."""
    page = documents.show_page(session, user_id, document_id, number)
    # The content of a stored document never changes, but it is private.
    headers = {"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"}
    return Response(page.content, media_type=page.media_type, headers=headers)


@app.get("/api/review/next")
def next_item(
    session: SessionDep,
    user_id: UserId,
    now: Now,
    tz: Timezone,
    settings: SettingsDep,
    deck_id: int | None = None,
) -> QueueOut:
    queue = reviews.get_queue(
        session,
        user_id,
        now,
        tz,
        new_items_per_day=settings.new_items_per_day,
        deck_id=deck_id,
    )
    item = queue.item
    return QueueOut(
        item=item
        and ItemOut(
            id=item.id,
            deck_name=item.deck.name,
            domain=item.deck.domain,
            question_type=item.question_type,
            prompt=item.prompt,
            answer=item.answer,
            choices=item.choices,
            explanation=item.explanation,
            document_id=item.document_id,
            source_page=item.source_page,
            source_quote=item.source_quote,
        ),
        reason=queue.reason,
        due=queue.due,
        new_left_today=queue.new_left_today,
        reviewed_today=queue.reviewed_today,
        next_due_at=queue.next_due_at,
    )


@app.post("/api/review/{item_id}")
def review_item(
    item_id: int, body: ReviewIn, session: SessionDep, user_id: UserId, now: Now
) -> ReviewOut:
    event = reviews.record_review(
        session,
        user_id,
        item_id,
        body.client_event_id,
        body.grade,
        body.duration_ms,
        now,
        body.typed_answer,
    )
    return ReviewOut.model_validate(event)


@app.post("/api/review/{item_id}/check")
def check_answer(item_id: int, body: CheckIn, session: SessionDep, user_id: UserId) -> CheckOut:
    """Check a typed answer before it is graded. Nothing is stored."""
    return CheckOut(
        correct=reviews.check_typed_answer(session, user_id, item_id, body.typed_answer)
    )


@app.post("/api/review/{item_id}/probe", status_code=204)
def answer_probe(
    item_id: int, body: ReviewIn, session: SessionDep, user_id: UserId, now: Now, tz: Timezone
) -> None:
    reviews.record_probe(
        session, user_id, item_id, body.client_event_id, body.grade, body.duration_ms, now, tz
    )


@app.get("/api/progress")
def get_progress(session: SessionDep, user_id: UserId, now: Now, tz: Timezone) -> ProgressOut:
    return ProgressOut.model_validate(progress.get_progress(session, user_id, now, tz))


if static_dir := get_settings().static_dir:
    app.mount("/", StaticFiles(directory=static_dir, html=True))
