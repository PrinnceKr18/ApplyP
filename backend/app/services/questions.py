"""Answering application-form questions, and the user's encrypted answer bank."""

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.generated import AnswerBankEntry
from app.db.models.user import User
from app.documents import questions as qa
from app.documents.factcheck import Context
from app.documents.tailor import build_inputs
from app.llm.gateway import LLMGateway
from app.matching.taxonomy import get_taxonomy
from app.schemas.generated import AnswerIn, AnswerOut, AnswerSentence, CitedFact, QuestionAnswer
from app.services import matching as matching_service
from app.services.generated import load_facts
from app.services.keyring import user_cipher


class AnswerNotFoundError(Exception):
    pass


def _aad(entry_id: uuid.UUID) -> bytes:
    return f"answer_bank:{entry_id}:answer".encode()


# ---------- the answer bank ----------


async def list_answers(db: AsyncSession, user: User) -> list[AnswerOut]:
    rows = (
        await db.execute(
            select(AnswerBankEntry)
            .where(AnswerBankEntry.user_id == user.id)
            .order_by(AnswerBankEntry.category, AnswerBankEntry.question)
        )
    ).scalars()
    cipher = await user_cipher(db, user)
    return [
        AnswerOut(
            id=r.id,
            question=r.question,
            category=r.category,
            is_sensitive=r.is_sensitive,
            answer=cipher.decrypt(r.answer_encrypted, _aad(r.id)),
            updated_at=r.updated_at,
        )
        for r in rows
    ]


async def save_answer(
    db: AsyncSession, user: User, body: AnswerIn, entry_id: uuid.UUID | None = None
) -> AnswerOut:
    """Create an answer, or replace one (by id, or by the same question)."""
    category = body.category or qa.classify(body.question)
    normalized = qa.normalize_question(body.question)
    if entry_id is not None:
        row = await db.get(AnswerBankEntry, entry_id)
        if row is None or row.user_id != user.id:
            raise AnswerNotFoundError
    else:
        new_id = uuid.uuid4()
        stmt = insert(AnswerBankEntry).values(
            id=new_id,
            user_id=user.id,
            question=body.question.strip(),
            normalized_question=normalized,
            category=category,
            is_sensitive=category in qa.SENSITIVE,
            answer_encrypted="",
        )
        await db.execute(stmt.on_conflict_do_nothing(constraint="uq_answer_bank_user_question"))
        row = (
            await db.execute(
                select(AnswerBankEntry).where(
                    AnswerBankEntry.user_id == user.id,
                    AnswerBankEntry.normalized_question == normalized,
                )
            )
        ).scalar_one()
    row.question = body.question.strip()
    row.normalized_question = normalized
    row.category = category
    row.is_sensitive = category in qa.SENSITIVE
    cipher = await user_cipher(db, user)
    row.answer_encrypted = cipher.encrypt(body.answer.strip(), _aad(row.id))
    await db.commit()
    await db.refresh(row)
    return AnswerOut(
        id=row.id,
        question=row.question,
        category=row.category,
        is_sensitive=row.is_sensitive,
        answer=body.answer.strip(),
        updated_at=row.updated_at,
    )


async def delete_answer(db: AsyncSession, user: User, entry_id: uuid.UUID) -> None:
    row = await db.get(AnswerBankEntry, entry_id)
    if row is None or row.user_id != user.id:
        raise AnswerNotFoundError
    await db.delete(row)
    await db.commit()


# ---------- answering ----------

_SENSITIVE_NOTE = (
    "ApplyP never guesses {what}. Answer it yourself; if you save your answer in the answer bank, "
    "it will be offered next time, and you will still approve it for each application."
)
_WHAT = {
    "salary": "salary or CTC figures",
    "notice_availability": "your notice period or availability",
    "work_authorization": "work authorization or visa status",
    "demographic": "personal or demographic details",
    "legal_consent": "answers to legal, consent or declaration questions",
}


async def answer(
    db: AsyncSession,
    user: User,
    question: str,
    job_id: uuid.UUID | None,
    gateway: LLMGateway | None,
) -> QuestionAnswer:
    """Raises JobNotFoundError or NoProfileError."""
    category = qa.classify(question)
    sensitive = category in qa.SENSITIVE
    bank = [
        qa.BankEntry(str(a.id), a.question, a.category, a.answer)
        for a in await list_answers(db, user)
    ]
    saved = qa.find_in_bank(question, category, bank)
    if saved is not None:
        return QuestionAnswer(
            category=category,
            sensitive=sensitive,
            status="answered",
            source="answer_bank",
            answer=saved.answer,
            sentences=[],
            bank_entry_id=uuid.UUID(saved.id),
            note="Your saved answer to this question. Check it still holds for this job.",
        )
    if sensitive:
        return QuestionAnswer(
            category=category,
            sensitive=True,
            status="needs_you",
            source=None,
            answer=None,
            sentences=[],
            note=_SENSITIVE_NOTE.format(what=_WHAT[category]),
        )
    if gateway is None:
        return _needs_you(category, "No AI provider is configured, so write this one yourself.")

    profile, _ = await matching_service.load_profile(db, user.id)
    facts = await load_facts(db, user.id)
    inputs = build_inputs(profile, facts)
    job_title, company, job_text = "", "", ""
    if job_id is not None:
        job, company = await matching_service.visible_job(db, user.id, job_id)
        job_title, job_text = job.title, job.description_text
    ctx = Context(
        facts=inputs.facts,
        taxonomy=get_taxonomy(),
        job_text=job_text,
        allowed_names=f"{job_title}\n{company}",
    )
    d = await qa.draft(gateway, question, inputs, ctx, job_title or "(not given)", company or "-")
    if d.status == "sensitive":
        return QuestionAnswer(
            category=category,
            sensitive=True,
            status="needs_you",
            source=None,
            answer=None,
            sentences=[],
            note="This looks like a personal, legal or compensation question. ApplyP doesn't "
            "draft those; answer it yourself.",
        )
    if d.status == "cannot_answer":
        return _needs_you(
            category, "Your profile doesn't say enough to answer this honestly. Answer it yourself."
        )
    if d.status == "unavailable":
        return _needs_you(
            category,
            f"The AI couldn't draft this ({d.problems[0]}). Answer it yourself or try again.",
        )
    if d.status == "failed":
        return _needs_you(
            category,
            "No drafted sentence passed the fact check"
            + (f": {d.problems[0]}" if d.problems else ".")
            + " Answer it yourself.",
        )
    by_id = inputs.facts
    sentences = [
        AnswerSentence(
            text=t,
            facts=[CitedFact(id=i, text=by_id[i].text, kind=by_id[i].kind) for i in ids],
            job_quote=q,
        )
        for t, ids, q in d.sentences
    ]
    note = "Drafted from your profile; every sentence passed the fact check."
    if d.problems:
        note = (
            f"Drafted from your profile. {len(d.problems)} sentence(s) failed the fact check "
            "and were removed."
        )
    return QuestionAnswer(
        category=category,
        sensitive=False,
        status="answered",
        source="ai",
        answer=" ".join(s.text for s in sentences),
        sentences=sentences,
        note=note + " Review it before using it.",
    )


def _needs_you(category: str, note: str) -> QuestionAnswer:
    return QuestionAnswer(
        category=category,
        sensitive=False,
        status="needs_you",
        source=None,
        answer=None,
        sentences=[],
        note=note,
    )
