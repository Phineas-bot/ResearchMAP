from functools import cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

MIN_PASSWORD_LENGTH = 12
# Bounded so an attacker cannot make hashing arbitrarily expensive.
MAX_PASSWORD_BYTES = 256

_hasher = PasswordHasher()


def password_problems(password: str) -> list[str]:
    problems: list[str] = []
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append(f"must contain at least {MIN_PASSWORD_LENGTH} characters")
    if len(password.encode()) > MAX_PASSWORD_BYTES:
        problems.append(f"must be at most {MAX_PASSWORD_BYTES} bytes")
    if password.strip() != password:
        problems.append("must not start or end with whitespace")
    return problems


def hash_password(password: str) -> str:
    return _hasher.hash(password)


@cache
def _decoy_hash() -> str:
    return _hasher.hash("researchmap-decoy-password")


def verify_password(password_hash: str | None, password: str) -> bool:
    """Verify in roughly constant time, even for unknown users or unset passwords."""
    too_long = len(password.encode()) > MAX_PASSWORD_BYTES
    try:
        if password_hash is None or too_long:
            # Spend comparable time, but never compare a truncated or unbounded input.
            if too_long:
                password = "x" * MIN_PASSWORD_LENGTH
            _hasher.verify(_decoy_hash(), password)
            return False
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)
