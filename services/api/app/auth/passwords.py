from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()  # Argon2id with the library's recommended parameters
_NO_ACCOUNT = _hasher.hash("no account has this password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    """Pass None for an unknown account: it takes as long as a real check, so timing reveals nothing."""
    try:
        _hasher.verify(stored or _NO_ACCOUNT, password)
    except (VerificationError, InvalidHashError):
        return False
    return stored is not None
