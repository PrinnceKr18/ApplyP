"""Encrypted file storage on local disk (object storage can replace it behind the same API).

Files are encrypted with the owning user's data key and bound to their document id, so a file
copied to another document's key fails to decrypt.
"""

import os
import uuid
from pathlib import Path

from app.core.config import get_settings
from app.core.crypto import FieldCipher


def _root() -> Path:
    return Path(get_settings().storage_dir).resolve()


def storage_key(user_id: uuid.UUID, document_id: uuid.UUID) -> str:
    return f"{user_id}/{document_id}.bin"


def _path(key: str) -> Path:
    root = _root()
    path = (root / key).resolve()
    if root not in path.parents:  # keys are generated, but never trust a path blindly
        raise ValueError("Invalid storage key")
    return path


def _aad(document_id: uuid.UUID) -> bytes:
    return f"documents:{document_id}".encode()


def put(key: str, document_id: uuid.UUID, data: bytes, cipher: FieldCipher) -> None:
    path = _path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(cipher.encrypt_bytes(data, _aad(document_id)))
    os.replace(tmp, path)


def get(key: str, document_id: uuid.UUID, cipher: FieldCipher) -> bytes:
    return cipher.decrypt_bytes(_path(key).read_bytes(), _aad(document_id))


def delete(key: str) -> None:
    _path(key).unlink(missing_ok=True)
