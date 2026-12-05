"""Per-user envelope encryption.

Each user gets a random AES-256 data key. It is stored only wrapped (encrypted) by the master
key from APPLYP_ENCRYPTION_KEY, bound to the user's id. Field values are encrypted with the
user's data key and bound to their row and column.
"""

import base64

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import FieldCipher
from app.db.models.user import User


class EncryptionNotConfiguredError(RuntimeError):
    pass


def _master_cipher() -> FieldCipher:
    key = get_settings().encryption_key
    if key is None:
        raise EncryptionNotConfiguredError(
            'APPLYP_ENCRYPTION_KEY is not set. Generate one with: python -c "from '
            'app.core.crypto import FieldCipher; print(FieldCipher.generate_key())"'
        )
    return FieldCipher(key.get_secret_value())


def _aad(user: User) -> bytes:
    return f"users:{user.id}:data_key".encode()


async def user_cipher(db: AsyncSession, user: User) -> FieldCipher:
    """Return the cipher for ``user``'s data, creating their data key on first use."""
    master = _master_cipher()
    if user.wrapped_data_key is None:
        # Lock the row so two concurrent first uses don't create two different keys.
        locked = (
            await db.execute(select(User).where(User.id == user.id).with_for_update())
        ).scalar_one()
        if locked.wrapped_data_key is None:
            locked.wrapped_data_key = master.encrypt(FieldCipher.generate_key(), _aad(locked))
            await db.flush()
        user = locked
    assert user.wrapped_data_key is not None
    data_key = master.decrypt(user.wrapped_data_key, _aad(user))
    # Sanity check: the unwrapped key must be a valid 32-byte base64 key.
    if len(base64.b64decode(data_key)) != 32:
        raise RuntimeError("Corrupt data key")
    return FieldCipher(data_key)
