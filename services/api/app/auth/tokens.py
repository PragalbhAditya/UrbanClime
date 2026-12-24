import hashlib
import secrets


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Tokens carry 256 random bits, so a plain SHA-256 is enough. Only the hash is stored."""
    return hashlib.sha256(token.encode()).hexdigest()
