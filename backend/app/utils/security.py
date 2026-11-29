from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from jwt import InvalidTokenError
from passlib.context import CryptContext
from passlib.exc import InvalidHashError, UnknownHashError

from app.config import settings


password_context = CryptContext(
    schemes=["bcrypt_sha256", "bcrypt"],
    deprecated=["bcrypt"],
)


def hash_password(password: str) -> str:
    return password_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return password_context.verify(plain_password, hashed_password)
    except (ValueError, InvalidHashError, UnknownHashError):
        # Legacy/corrupted hashes should not crash auth flow.
        return False


def verify_and_upgrade_password(plain_password: str, hashed_password: str) -> tuple[bool, str | None]:
    """Verify old bcrypt hashes and replace them with a full-password hash on login."""
    try:
        return password_context.verify_and_update(plain_password, hashed_password)
    except (ValueError, InvalidHashError, UnknownHashError):
        return False, None


def create_access_token(
    subject: str,
    expires_delta: Optional[timedelta] = None,
    *,
    token_version: int = 0,
) -> str:
    if expires_delta is None:
        expires_delta = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    expire = datetime.now(timezone.utc) + expires_delta

    payload = {
        "sub": subject,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "ver": token_version,
    }

    encoded_jwt = jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM
    )

    return encoded_jwt


def decode_access_token_payload(token: str) -> dict | None:
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM]
        )

        if not isinstance(payload.get("sub"), str) or not payload["sub"]:
            return None
        version = payload.get("ver", 0)  # Existing tokens belong to version zero.
        if type(version) is not int or version < 0:
            return None
        return payload

    except InvalidTokenError:
        return None


def decode_access_token(token: str) -> str | None:
    payload = decode_access_token_payload(token)
    return payload["sub"] if payload else None
