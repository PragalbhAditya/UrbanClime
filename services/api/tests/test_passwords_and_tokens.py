from app.auth.passwords import hash_password, verify_password
from app.auth.tokens import hash_token, new_token


def test_password_round_trip():
    stored = hash_password("correct horse battery")
    assert stored.startswith("$argon2id$")
    assert verify_password(stored, "correct horse battery")
    assert not verify_password(stored, "wrong horse battery")


def test_unknown_account_never_verifies():
    assert not verify_password(None, "anything")


def test_tokens_are_unique_and_stored_only_as_a_hash():
    first, second = new_token(), new_token()
    assert first != second
    assert len(first) >= 43
    assert first not in hash_token(first)
    assert hash_token(first) == hash_token(first)
