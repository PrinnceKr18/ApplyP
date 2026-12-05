"""AES-256-GCM field encryption for sensitive columns (marked 🔒 in docs/ARCHITECTURE.md).

Ciphertext layout (base64): version byte | 12-byte nonce | ciphertext+tag.
``associated_data`` binds a value to its row/column (e.g. b"users:<id>:phone") so an
encrypted value copied into another row fails to decrypt.
"""

import base64
import binascii
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_VERSION = b"\x01"
_NONCE_LEN = 12


class DecryptionError(Exception):
    """Raised when a value cannot be decrypted (wrong key, tampering, wrong context)."""


class FieldCipher:
    def __init__(self, key_b64: str) -> None:
        try:
            key = base64.b64decode(key_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("Encryption key must be valid base64") from exc
        if len(key) != 32:
            raise ValueError("Encryption key must decode to exactly 32 bytes (AES-256)")
        self._aead = AESGCM(key)

    @staticmethod
    def generate_key() -> str:
        return base64.b64encode(AESGCM.generate_key(bit_length=256)).decode("ascii")

    def encrypt(self, plaintext: str, associated_data: bytes = b"") -> str:
        nonce = os.urandom(_NONCE_LEN)
        ct = self._aead.encrypt(nonce, plaintext.encode("utf-8"), associated_data)
        return base64.b64encode(_VERSION + nonce + ct).decode("ascii")

    def encrypt_bytes(self, data: bytes, associated_data: bytes = b"") -> bytes:
        nonce = os.urandom(_NONCE_LEN)
        return _VERSION + nonce + self._aead.encrypt(nonce, data, associated_data)

    def decrypt_bytes(self, blob: bytes, associated_data: bytes = b"") -> bytes:
        if len(blob) < 1 + _NONCE_LEN + 16 or blob[:1] != _VERSION:
            raise DecryptionError("Unsupported or truncated ciphertext")
        nonce, ct = blob[1 : 1 + _NONCE_LEN], blob[1 + _NONCE_LEN :]
        try:
            return self._aead.decrypt(nonce, ct, associated_data)
        except InvalidTag as exc:
            raise DecryptionError("Ciphertext failed authentication") from exc

    def decrypt(self, token: str, associated_data: bytes = b"") -> str:
        try:
            raw = base64.b64decode(token, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise DecryptionError("Malformed ciphertext") from exc
        if len(raw) < 1 + _NONCE_LEN + 16 or raw[:1] != _VERSION:
            raise DecryptionError("Unsupported or truncated ciphertext")
        nonce, ct = raw[1 : 1 + _NONCE_LEN], raw[1 + _NONCE_LEN :]
        try:
            return self._aead.decrypt(nonce, ct, associated_data).decode("utf-8")
        except InvalidTag as exc:
            raise DecryptionError("Ciphertext failed authentication") from exc
