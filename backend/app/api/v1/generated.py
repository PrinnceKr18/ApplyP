"""Tailored resumes and cover letters, form questions, and the answer bank."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.deps import Auth, DbSession, Dispatch
from app.core.rate_limit import RedisFailureLimiter
from app.core.redis import get_redis
from app.llm.gateway import LLMGateway, build_gateway
from app.schemas.generated import (
    AnswerIn,
    AnswerOut,
    GeneratedDetail,
    GeneratedSummary,
    GenerateRequest,
    QuestionAnswer,
    QuestionRequest,
)
from app.services import generated as docs
from app.services import questions
from app.services.jobs import JobNotFoundError
from app.services.matching import NoProfileError

router = APIRouter(tags=["documents"])

NO_PROFILE = "Create your profile first: documents and answers are built from it."
MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def get_doc_gateway() -> LLMGateway | None:
    gateway = build_gateway()
    return gateway if gateway.providers else None


def get_generate_limiter() -> RedisFailureLimiter:
    return RedisFailureLimiter(
        get_redis(), namespace="doc-generate", max_failures=20, window_s=3600
    )


def get_question_limiter() -> RedisFailureLimiter:
    return RedisFailureLimiter(get_redis(), namespace="question", max_failures=60, window_s=3600)


async def _spend(limiter: RedisFailureLimiter, key: str, what: str) -> None:
    if await limiter.is_blocked(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"Too many {what} this hour")
    await limiter.register_failure(key)


@router.post(
    "/jobs/{job_id}/documents",
    response_model=GeneratedSummary,
    status_code=status.HTTP_202_ACCEPTED,
)
async def generate_document(
    job_id: uuid.UUID,
    body: GenerateRequest,
    ctx: Auth,
    db: DbSession,
    dispatch: Dispatch,
    limiter: Annotated[RedisFailureLimiter, Depends(get_generate_limiter)],
) -> GeneratedSummary:
    """Write a resume or cover letter tailored to this job, in the background. Every line
    cites your profile; you review and approve it before it can be used."""
    await _spend(limiter, str(ctx.user.id), "documents")
    try:
        doc = await docs.create(db, ctx.user.id, job_id, body.kind)
    except JobNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found") from exc
    except NoProfileError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, NO_PROFILE) from exc
    dispatch("documents.generate", doc.id)
    return docs.summary(doc)


@router.get("/generated-documents", response_model=list[GeneratedSummary])
async def list_documents(
    ctx: Auth, db: DbSession, job_id: uuid.UUID | None = None
) -> list[GeneratedSummary]:
    return await docs.list_documents(db, ctx.user.id, job_id)


@router.get("/generated-documents/{doc_id}", response_model=GeneratedDetail)
async def get_document(doc_id: uuid.UUID, ctx: Auth, db: DbSession) -> GeneratedDetail:
    try:
        return await docs.detail(db, ctx.user.id, doc_id)
    except docs.DocumentNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found") from exc


@router.post("/generated-documents/{doc_id}/approve", response_model=GeneratedDetail)
async def approve_document(doc_id: uuid.UUID, ctx: Auth, db: DbSession) -> GeneratedDetail:
    try:
        return await docs.approve(db, ctx.user.id, doc_id)
    except docs.DocumentNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found") from exc
    except docs.NotApprovableError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.delete("/generated-documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(doc_id: uuid.UUID, ctx: Auth, db: DbSession) -> None:
    try:
        await docs.delete(db, ctx.user.id, doc_id)
    except docs.DocumentNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found") from exc


@router.get("/generated-documents/{doc_id}/file")
async def download_document(
    doc_id: uuid.UUID, ctx: Auth, db: DbSession, format: Literal["pdf", "docx"] = "pdf"
) -> Response:
    """The approved document as PDF or DOCX, with your name and contact details."""
    try:
        data, name = await docs.render_file(db, ctx.user, doc_id, format)
    except docs.DocumentNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found") from exc
    except docs.NotApprovableError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return Response(
        data,
        media_type=MIME[format],
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )


# ---------- questions and the answer bank ----------


@router.post("/questions/answer", response_model=QuestionAnswer)
async def answer_question(
    body: QuestionRequest,
    ctx: Auth,
    db: DbSession,
    gateway: Annotated[LLMGateway | None, Depends(get_doc_gateway)],
    limiter: Annotated[RedisFailureLimiter, Depends(get_question_limiter)],
) -> QuestionAnswer:
    """How ApplyP would answer an application-form question. Salary, notice period, work
    authorization, demographic and legal questions are answered only from your answer bank."""
    await _spend(limiter, str(ctx.user.id), "questions")
    try:
        return await questions.answer(db, ctx.user, body.question, body.job_id, gateway)
    except JobNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found") from exc
    except NoProfileError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, NO_PROFILE) from exc


@router.get("/answers", response_model=list[AnswerOut])
async def list_answers(ctx: Auth, db: DbSession) -> list[AnswerOut]:
    return await questions.list_answers(db, ctx.user)


@router.post("/answers", response_model=AnswerOut, status_code=status.HTTP_201_CREATED)
async def save_answer(body: AnswerIn, ctx: Auth, db: DbSession) -> AnswerOut:
    """Save your answer. Saving the same question again replaces the answer."""
    return await questions.save_answer(db, ctx.user, body)


@router.put("/answers/{entry_id}", response_model=AnswerOut)
async def update_answer(entry_id: uuid.UUID, body: AnswerIn, ctx: Auth, db: DbSession) -> AnswerOut:
    try:
        return await questions.save_answer(db, ctx.user, body, entry_id)
    except questions.AnswerNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Answer not found") from exc


@router.delete("/answers/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_answer(entry_id: uuid.UUID, ctx: Auth, db: DbSession) -> None:
    try:
        await questions.delete_answer(db, ctx.user, entry_id)
    except questions.AnswerNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Answer not found") from exc
