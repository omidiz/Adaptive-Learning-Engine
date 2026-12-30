"""Routes that turn documents into questions."""

from fastapi import APIRouter, BackgroundTasks, HTTPException, Response

from ale.content.generate import MAX_PAGES_PER_JOB, MAX_QUESTIONS_PER_JOB
from ale.content.llm import GenerationFailed
from ale.db.models import ItemDraft, JobMode
from ale.services import drafts, generation

from .deps import LanguageModelDep, Now, SessionDep, SettingsDep, UserId
from .schemas import (
    ApprovedOut,
    DraftIn,
    DraftOut,
    EdgeOut,
    EstimateIn,
    EstimateOut,
    GenerationOptionsOut,
    JobDetailOut,
    JobIn,
    JobOut,
    ListedJobOut,
    PastedReplyIn,
    QualityOut,
    RejectIn,
)

router = APIRouter(prefix="/api")


@router.get("/generation/options")
def get_options(model: LanguageModelDep) -> GenerationOptionsOut:
    return GenerationOptionsOut(
        api_available=model.is_available(),
        model=model.name,
        max_pages=MAX_PAGES_PER_JOB,
        max_questions=MAX_QUESTIONS_PER_JOB,
    )


@router.get("/generation/quality")
def get_quality(session: SessionDep, user_id: UserId) -> list[QualityOut]:
    return [QualityOut.model_validate(q) for q in drafts.get_quality(session, user_id)]


@router.post("/documents/{document_id}/estimate")
def estimate(
    document_id: int,
    body: EstimateIn,
    session: SessionDep,
    user_id: UserId,
    model: LanguageModelDep,
) -> EstimateOut:
    try:
        result = generation.estimate(
            session,
            user_id,
            model,
            document_id,
            body.first_page,
            body.last_page,
            body.question_count,
        )
    except GenerationFailed as error:
        raise HTTPException(502, {"code": error.code}) from None
    return EstimateOut.model_validate(result)


@router.get("/documents/{document_id}/jobs")
def list_jobs(document_id: int, session: SessionDep, user_id: UserId) -> list[ListedJobOut]:
    jobs = generation.list_jobs(session, user_id, document_id)
    pending = drafts.count_pending(session, document_id)
    return [
        ListedJobOut.model_validate(job).model_copy(update={"pending": pending.get(job.id, 0)})
        for job in jobs
    ]


@router.post("/documents/{document_id}/jobs")
def create_job(
    document_id: int,
    body: JobIn,
    background: BackgroundTasks,
    session: SessionDep,
    user_id: UserId,
    model: LanguageModelDep,
) -> JobOut:
    if body.mode is JobMode.API and not model.is_available():
        raise HTTPException(409, {"code": "no_api_key"})
    job = generation.create_job(
        session,
        user_id,
        document_id,
        body.first_page,
        body.last_page,
        body.question_count,
        body.mode,
    )
    if body.mode is JobMode.API:
        # Starts after the response, and so after the job is committed.
        background.add_task(generation.run_api_job, job.id, model)
    return JobOut.model_validate(job)


@router.get("/jobs/{job_id}")
def get_job(job_id: int, session: SessionDep, user_id: UserId) -> JobDetailOut:
    job = generation.get_job(session, user_id, job_id)
    return JobDetailOut(
        job=JobOut.model_validate(job),
        filename=job.document.filename,
        kind=job.document.kind,
        deck_id=job.document.deck_id,
        deck_name=job.document.deck.name,
        drafts=[_draft_out(d, concept) for d, concept in drafts.list_drafts(session, job)],
        edges=[EdgeOut.model_validate(e) for e in drafts.list_edges(session, job)],
    )


@router.get("/jobs/{job_id}/request")
def get_request(job_id: int, session: SessionDep, user_id: UserId) -> Response:
    """The text to paste into a chat."""
    job = generation.get_job(session, user_id, job_id)
    text = generation.job_request(session, job).as_chat_message()
    return Response(text, media_type="text/plain; charset=utf-8")


@router.get("/jobs/{job_id}/pages.pdf")
def get_job_pdf(job_id: int, session: SessionDep, user_id: UserId) -> Response:
    """The PDF to attach to the chat message: only the pages of this job."""
    pdf = generation.job_pdf(generation.get_job(session, user_id, job_id))
    if pdf is None:
        raise HTTPException(404, {"code": "document_not_found"})
    headers = {"Content-Disposition": f'attachment; filename="pages-{job_id}.pdf"'}
    return Response(pdf, media_type="application/pdf", headers=headers)


@router.post("/jobs/{job_id}/reply")
def submit_reply(job_id: int, body: PastedReplyIn, session: SessionDep, user_id: UserId) -> JobOut:
    return JobOut.model_validate(
        generation.submit_pasted_reply(session, user_id, job_id, body.text)
    )


@router.post("/jobs/{job_id}/approve-found")
def approve_all_found(
    job_id: int, session: SessionDep, user_id: UserId, settings: SettingsDep
) -> ApprovedOut:
    count = drafts.approve_all_found(
        session, user_id, job_id, experiment_enabled=settings.experiment_enabled
    )
    return ApprovedOut(approved=count)


@router.put("/drafts/{draft_id}")
def edit_draft(draft_id: int, body: DraftIn, session: SessionDep, user_id: UserId) -> DraftOut:
    content = drafts.DraftContent(**body.model_dump())
    return _draft_out(drafts.edit_draft(session, user_id, draft_id, content), None)


@router.post("/drafts/{draft_id}/approve")
def approve_draft(
    draft_id: int, session: SessionDep, user_id: UserId, settings: SettingsDep, now: Now
) -> DraftOut:
    draft = drafts.approve_draft(
        session, user_id, draft_id, now, experiment_enabled=settings.experiment_enabled
    )
    return _draft_out(draft, None)


@router.post("/drafts/{draft_id}/reject")
def reject_draft(
    draft_id: int, body: RejectIn, session: SessionDep, user_id: UserId, now: Now
) -> DraftOut:
    return _draft_out(drafts.reject_draft(session, user_id, draft_id, body.reason, now), None)


@router.delete("/concept-edges/{prerequisite_id}/{concept_id}", status_code=204)
def delete_edge(
    prerequisite_id: int, concept_id: int, session: SessionDep, user_id: UserId
) -> None:
    drafts.delete_edge(session, user_id, prerequisite_id, concept_id)


def _draft_out(draft: ItemDraft, concept: str | None) -> DraftOut:
    return DraftOut.model_validate(draft).model_copy(update={"concept": concept})
