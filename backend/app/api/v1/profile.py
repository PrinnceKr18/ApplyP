"""Candidate profile endpoints. Every query is scoped to the signed-in user."""

from fastapi import APIRouter, HTTPException, status

from app.api.deps import Auth, DbSession, Dispatch, reindex_profile
from app.schemas.profile import ProfileFactOut, ProfileOut, ProfileSaveRequest
from app.services import profile as profile_service

router = APIRouter(prefix="/profile", tags=["profile"])


@router.get("", response_model=ProfileOut)
async def get_profile(ctx: Auth, db: DbSession) -> ProfileOut:
    profile = await profile_service.get_profile(db, ctx.user)
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No profile yet")
    return profile


@router.put("", response_model=ProfileOut)
async def save_profile(
    body: ProfileSaveRequest, ctx: Auth, db: DbSession, dispatch: Dispatch
) -> ProfileOut:
    try:
        saved = await profile_service.save_profile(
            db, ctx.user, body.profile, body.expected_revision
        )
    except profile_service.RevisionConflictError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Profile was changed elsewhere (current revision {exc.current}). Reload and retry.",
        ) from exc
    reindex_profile(dispatch, ctx.user.id)
    return saved


@router.get("/facts", response_model=list[ProfileFactOut])
async def list_facts(ctx: Auth, db: DbSession) -> list[ProfileFactOut]:
    return [
        ProfileFactOut.model_validate(f) for f in await profile_service.list_facts(db, ctx.user)
    ]
