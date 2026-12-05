"""Writing and verifying the hash-chained audit log."""

import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redaction import redact
from app.db.models.audit import AuditLog

GENESIS_HASH = "0" * 64
# Serializes appends so two transactions can't both chain onto the same previous row.
_AUDIT_LOCK_KEY = 0x41505059_41554454  # "APPYAUDT"


def _row_hash(prev_hash: str, payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256((prev_hash + canonical).encode("utf-8")).hexdigest()


def _payload(
    user_id: uuid.UUID | None,
    actor: str,
    action: str,
    entity_type: str | None,
    entity_id: str | None,
    details: dict[str, Any],
) -> dict[str, Any]:
    return {
        "user_id": str(user_id) if user_id else None,
        "actor": actor,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "details": details,
    }


async def record(
    session: AsyncSession,
    *,
    action: str,
    actor: str = "user",
    user_id: uuid.UUID | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Append an audit entry inside the caller's transaction (committed with it)."""
    safe_details: dict[str, Any] = redact(details or {})
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _AUDIT_LOCK_KEY})
    prev = (
        await session.execute(select(AuditLog.hash).order_by(AuditLog.seq.desc()).limit(1))
    ).scalar_one_or_none() or GENESIS_HASH
    payload = _payload(user_id, actor, action, entity_type, entity_id, safe_details)
    entry = AuditLog(
        user_id=user_id,
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=safe_details,
        prev_hash=prev,
        hash=_row_hash(prev, payload),
    )
    session.add(entry)
    await session.flush()
    return entry


@dataclass(frozen=True)
class ChainReport:
    ok: bool
    checked: int
    first_bad_seq: int | None = None


async def verify_chain(session: AsyncSession) -> ChainReport:
    prev = GENESIS_HASH
    checked = 0
    rows = await session.stream_scalars(select(AuditLog).order_by(AuditLog.seq))
    async for row in rows:
        payload = _payload(
            row.user_id, row.actor, row.action, row.entity_type, row.entity_id, row.details
        )
        if row.prev_hash != prev or row.hash != _row_hash(prev, payload):
            return ChainReport(ok=False, checked=checked, first_bad_seq=row.seq)
        prev = row.hash
        checked += 1
    return ChainReport(ok=True, checked=checked)
