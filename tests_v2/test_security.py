import pytest

from v2_backend.security import hash_password, hash_token, new_opaque_token, verify_password


def test_password_hash_is_not_plaintext_and_verifies():
    password = "Correct-Horse-Battery-42!"
    encoded = hash_password(password)
    assert encoded != password
    assert encoded.startswith("$argon2id$")
    assert verify_password(encoded, password)
    assert not verify_password(encoded, "wrong-password")


def test_password_policy_rejects_short_password():
    with pytest.raises(ValueError):
        hash_password("short")


def test_opaque_tokens_are_random_and_stored_as_hashes():
    token = new_opaque_token()
    assert len(token) >= 40
    assert hash_token(token) != token
    assert hash_token(token) == hash_token(token)
