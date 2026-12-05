import base64

import pytest

from app.core.crypto import DecryptionError, FieldCipher


@pytest.fixture
def cipher() -> FieldCipher:
    return FieldCipher(FieldCipher.generate_key())


def test_round_trip(cipher: FieldCipher) -> None:
    token = cipher.encrypt("+91 98765 43210", b"profiles:1:phone")
    assert "98765" not in token
    assert cipher.decrypt(token, b"profiles:1:phone") == "+91 98765 43210"


def test_same_plaintext_encrypts_differently(cipher: FieldCipher) -> None:
    assert cipher.encrypt("x") != cipher.encrypt("x")


def test_value_moved_to_another_row_fails(cipher: FieldCipher) -> None:
    token = cipher.encrypt("secret", b"profiles:1:phone")
    with pytest.raises(DecryptionError):
        cipher.decrypt(token, b"profiles:2:phone")


def test_wrong_key_fails(cipher: FieldCipher) -> None:
    token = cipher.encrypt("secret")
    other = FieldCipher(FieldCipher.generate_key())
    with pytest.raises(DecryptionError):
        other.decrypt(token)


def test_tampering_is_detected(cipher: FieldCipher) -> None:
    raw = bytearray(base64.b64decode(cipher.encrypt("secret")))
    raw[-1] ^= 0x01
    with pytest.raises(DecryptionError):
        cipher.decrypt(base64.b64encode(bytes(raw)).decode())


@pytest.mark.parametrize("bad", ["not base64!", base64.b64encode(b"short").decode()])
def test_invalid_keys_are_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        FieldCipher(bad)
