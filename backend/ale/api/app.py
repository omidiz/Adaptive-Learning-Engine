from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import StringConstraints
from sqlalchemy import select

from ale.config import get_settings
from ale.content import importers
from ale.db.models import Domain
from ale.services import library, progress, reviews

from .deps import Now, SessionDep, SettingsDep, Timezone, UserId
from .schemas import (
    DeckOut,
    ImportOut,
    ItemOut,
    ProgressOut,
    QueueOut,
    ReviewIn,
    ReviewOut,
    SkippedOut,
)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024

DeckName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200), Form()
]

app = FastAPI(title="Adaptive Learning Engine")


# Raised by services; the transaction is rolled back before the response is sent.
ERRORS: dict[type[Exception], tuple[int, str]] = {
    reviews.ItemNotFound: (404, "item_not_found"),
    reviews.NotDue: (409, "not_due"),
    reviews.EventConflict: (409, "event_conflict"),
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
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, {"code": "file_too_large"})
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
        session, user_id, item_id, body.client_event_id, body.grade, body.duration_ms, now
    )
    return ReviewOut.model_validate(event)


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
