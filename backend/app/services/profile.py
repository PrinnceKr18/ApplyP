"""Loading and saving a user's candidate profile."""

import json

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.profile import CandidateProfileRow, ProfileFact
from app.db.models.user import User
from app.schemas.profile import CandidateProfile, PersonalDetails, ProfileOut
from app.services import audit
from app.services.keyring import user_cipher
from app.services.profile_facts import assign_item_ids, derive_facts


class RevisionConflictError(Exception):
    def __init__(self, current: int) -> None:
        super().__init__(f"Profile changed since revision you edited (now {current})")
        self.current = current


def _aad(row: CandidateProfileRow) -> bytes:
    return f"candidate_profiles:{row.id}:personal".encode()


async def get_profile(db: AsyncSession, user: User) -> ProfileOut | None:
    row = (
        await db.execute(select(CandidateProfileRow).where(CandidateProfileRow.user_id == user.id))
    ).scalar_one_or_none()
    if row is None:
        return None
    cipher = await user_cipher(db, user)
    personal = PersonalDetails.model_validate_json(
        cipher.decrypt(row.personal_encrypted, _aad(row))
    )
    profile = CandidateProfile.model_validate({**row.document, "personal": personal})
    return ProfileOut(revision=row.revision, profile=profile)


async def save_profile(
    db: AsyncSession,
    user: User,
    profile: CandidateProfile,
    expected_revision: int,
    *,
    commit: bool = True,
) -> ProfileOut:
    """Replace the user's profile. ``expected_revision`` guards against lost updates."""
    row = (
        await db.execute(
            select(CandidateProfileRow)
            .where(CandidateProfileRow.user_id == user.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    current = row.revision if row else 0
    if current != expected_revision:
        raise RevisionConflictError(current)

    profile = assign_item_ids(profile.model_copy(deep=True))
    cipher = await user_cipher(db, user)
    document = profile.model_dump(mode="json", exclude={"personal"})

    if row is None:
        row = CandidateProfileRow(
            user_id=user.id, revision=1, document=document, personal_encrypted=""
        )
        db.add(row)
        await db.flush()  # assigns row.id, needed to bind the ciphertext to this row
    else:
        row.revision += 1
        row.document = document
    row.personal_encrypted = cipher.encrypt(
        json.dumps(profile.personal.model_dump(mode="json")), _aad(row)
    )

    facts = derive_facts(user.id, profile)
    keep_ids = [f.id for f in facts]
    await db.execute(
        delete(ProfileFact).where(ProfileFact.user_id == user.id, ProfileFact.id.not_in(keep_ids))
    )
    if facts:
        stmt = insert(ProfileFact).values(
            [
                {
                    "id": f.id,
                    "user_id": user.id,
                    "kind": f.kind,
                    "owner_id": f.owner_id,
                    "ordinal": f.ordinal,
                    "text": f.text,
                    "structured": f.structured,
                }
                for f in facts
            ]
        )
        # Same id means same text: refresh only the position and context, keep the embedding.
        await db.execute(
            stmt.on_conflict_do_update(
                index_elements=[ProfileFact.id],
                set_={"ordinal": stmt.excluded.ordinal, "structured": stmt.excluded.structured},
            )
        )

    await audit.record(
        db,
        action="profile.saved",
        user_id=user.id,
        entity_type="candidate_profile",
        entity_id=str(row.id),
        details={"revision": row.revision, "fact_count": len(facts)},
    )
    if commit:
        await db.commit()
    return ProfileOut(revision=row.revision, profile=profile)


async def list_facts(db: AsyncSession, user: User) -> list[ProfileFact]:
    result = await db.execute(
        select(ProfileFact)
        .where(ProfileFact.user_id == user.id)
        .order_by(ProfileFact.kind, ProfileFact.owner_id, ProfileFact.ordinal)
    )
    return list(result.scalars())
